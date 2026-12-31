"""カラス：死んだあとの支度・鳴くこと・鳴きまね・情報が漏れないこと"""
import json
import math

import pytest

from fuyugomori.config import make_config
from fuyugomori.game import Command, band_of
from fuyugomori.meeting import Meeting
from fuyugomori.players.base import View
from fuyugomori.players.crow import Pilot, bands_left
from fuyugomori.session import Session

from .conftest import put, run, V1
from .test_game import PLAZA, strike
from .test_room import table          # noqa: F401  部屋のテストの道具

ROLES = {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager", "ツバサ": "villager", "ナギサ": "villager", "ヒナタ": "wolf"}
AWAY = {n: (6, 9) for n in ("ツバサ", "ナギサ", "ヒナタ")}


def fallen(make_game, **cfg):
    """イツキがアキラに襲われて、カラスになった試合。鳴く仕組みをすぐ確かめられるよう、その日から鳴ける設定にしてある"""
    g = make_game(roles=ROLES, **{"day_seconds": 60, "caw_same_day": True, "crow_caw": True, "crow_mimic": True, **cfg})
    strike(g, **AWAY)
    return g


def to_dusk(g):
    while g.phase == "day":
        g.step({})
    return Meeting(g)


def test_the_dead_villager_flies_over_walls_and_finishes_chores(make_game):
    g = fallen(make_game, day_seconds=900)
    p, pilot = g.players["イツキ"], Pilot(View(g, "イツキ"))
    assert p.crow and not p.alive
    p.x, p.y = 30.0, 1.5                                       # 森の上。歩いては入れない
    assert g.village.solid(30, 1)
    ticks = 0
    while any(c.stage != "done" for c in p.chores) and ticks < 900 * 19:
        g.step({"イツキ": pilot.chore()})
        ticks += 1
    assert all(c.stage == "done" for c in p.chores) and g.progress()[0] == g.cfg.chores
    assert all(d["crow"] for d in g.deliveries)


def test_flying_is_not_faster_than_the_set_speed(make_game):
    g = fallen(make_game)
    p = g.players["イツキ"]
    x, y = p.x, p.y
    run(g, 20, イツキ=dict(mx=9.0, my=9.0))
    assert math.hypot(p.x - x, p.y - y) <= g.cfg.crow_speed + 1e-6
    run(g, 60 * 18, イツキ=dict(mx=-1.0, my=-1.0))
    assert p.x >= 0 and p.y >= 0                               # 村の外へは出ない


def test_killing_does_not_remove_chores_from_the_village(make_game):
    g = fallen(make_game)
    assert g.progress()[1] == 5 * g.cfg.chores
    to_dusk(g)
    g.close_meeting("カエデ")                                  # 追放された村人も、次の朝から続ける
    assert g.players["カエデ"].crow and g.progress()[1] == 5 * g.cfg.chores
    assert not any(c.inherited_from for q in g.villagers() for c in q.chores)


def test_the_living_never_see_or_hear_a_crow(make_game):
    g = fallen(make_game)
    p, q = g.players["イツキ"], g.players["シオン"]
    q.x, q.y = p.x + 1, p.y
    g.step({"イツキ": Command(say="アキラが人狼だ")})
    assert "イツキ" not in q.seen.people and q.seen.crows == []
    assert not any("アキラが人狼" in g.memories["シオン"].text(e) for e in g.memories["シオン"].entries)
    assert "シオン" in p.seen.people                           # カラスからは見える
    n = len(g.memories["シオン"].entries)
    g.step({"イツキ": Command(act="caw")})
    assert g.caws and len(g.memories["シオン"].entries) == n    # 鳴き声も、その場では伝わらない


def test_only_the_first_dead_villager_can_caw_once_a_day(make_game):
    g = fallen(make_game)
    g.players["ヒナタ"].cooldown = 0
    put(g, ヒナタ=(6, 20), シオン=(7, 20))
    g.step({"ヒナタ": Command(act="attack")})
    assert g.caller == "イツキ" and g.can_caw(g.players["イツキ"]) and not g.can_caw(g.players["シオン"])
    g.step({"イツキ": Command(act="caw"), "シオン": Command(act="caw")})
    g.step({"イツキ": Command(act="caw")})
    assert [e["who"] for e in g.events if e["kind"] == "caw"] == ["イツキ"]
    to_dusk(g)
    g.close_meeting(None)
    assert g.can_caw(g.players["イツキ"])                      # 次の日は、また鳴ける


def test_meeting_hears_only_area_and_band(make_game):
    g = fallen(make_game)
    g.step({"イツキ": Command(act="caw")})
    m = to_dusk(g)
    text = "\n".join(m.facts())
    assert "カラス：朝のうち、南西のほうで鳴く声がした" in text and "広場" not in text and "鳴きまね" not in text
    assert set(g.call["caw"]) == {"area", "band"}
    ev = next(e for e in g.events if e["kind"] == "meeting_open")
    assert ev["caw_by"] == "イツキ" and ev["caw_mimic"] is False          # 正解には残る


def test_the_experiment_rules_have_no_caws(make_game):
    """既定（実験で使う決まり）では、カラスは支度を続けるだけ。鳴き声のことは、寄り合いにも、LLM に渡す文にも出ない"""
    from fuyugomori.players.llm import LlmSettings, llm_factory
    g = make_game(roles=ROLES, day_seconds=60)
    strike(g, **AWAY)
    p = g.players["イツキ"]
    assert p.crow and not g.can_caw(p)
    run(g, 100, イツキ=dict(act="caw"))
    text = "\n".join(to_dusk(g).facts())
    g.close_meeting("ヒナタ")
    assert not g.can_caw(p) and not g.can_caw(g.players["ヒナタ"]) and not any(e["kind"] == "caw" for e in g.events)
    rules = llm_factory("all", LlmSettings(base_url="http://127.0.0.1:9"))(View(g, "シオン")).system
    assert "鳴" not in text and "鳴" not in rules and "カラスになって村に残る" in rules and "[[" not in rules


def test_the_dead_caw_only_from_the_next_morning(make_game):
    assert make_config(V1).caw_same_day is False
    g = fallen(make_game, caw_same_day=False)
    p = g.players["イツキ"]
    run(g, 60 * 20 - 100, イツキ=dict(act="caw"))              # 当日は、何度押しても鳴けない
    assert g.phase == "day" and not g.can_caw(p) and not any(e["kind"] == "caw" for e in g.events)
    assert not any(f.startswith("カラス") for f in to_dusk(g).facts())      # まだ誰も鳴けない日なので、触れない
    g.close_meeting(None)
    assert g.can_caw(p)
    assert "カラス：今日は鳴かなかった" in to_dusk(g).facts()
    g.close_meeting(None)
    g.step({"イツキ": Command(act="caw")})
    assert any(e["kind"] == "caw" and e["day"] == 3 for e in g.events)


def test_silence_is_announced_the_same_way_with_or_without_a_crow(make_game):
    g = make_game(roles=ROLES, day_seconds=20, caw_same_day=True, crow_caw=True)
    assert "カラス：今日は鳴かなかった" in to_dusk(g).facts()
    assert "カラス：今日は鳴かなかった" in to_dusk(fallen(make_game, day_seconds=20)).facts()


def test_an_exiled_wolf_replaces_the_real_caw_once(make_game):
    g = fallen(make_game)
    to_dusk(g)
    g.close_meeting("ヒナタ")
    wolf, crow = g.players["ヒナタ"], g.players["イツキ"]
    assert wolf.crow and g.can_caw(wolf) and g.doable(wolf) is None            # 人狼は、支度をしない
    crow.x, crow.y = g.village.center("祠")
    wolf.x, wolf.y = g.village.center("桟橋")
    g.step({"イツキ": Command(act="caw"), "ヒナタ": Command(act="caw")})
    assert len(g.caws) == 2
    facts = "\n".join(to_dusk(g).facts())
    assert "南西のほうで鳴く声" in facts and "北東" not in facts               # ほんものは読み上げられず、見分けも付かない
    g.close_meeting(None)
    assert not g.can_caw(wolf) and g.can_caw(crow)


@pytest.mark.parametrize("cfg,line", [({"crow_caw": False}, False), ({"crow_mimic": False}, True), ({"crows": False}, False)])
def test_conditions_can_be_switched_off(make_game, cfg, line):
    g = fallen(make_game, **cfg)
    crow = g.players["イツキ"]
    assert crow.crow == g.cfg.crows and g.can_caw(crow) == line
    assert any(f.startswith("カラス：") for f in to_dusk(g).facts()) == line
    g.close_meeting("ヒナタ")
    assert not g.can_caw(g.players["ヒナタ"])


def test_crow_goods_are_kept_out_of_the_ledger(make_game):
    g = fallen(make_game, day_seconds=900)
    pilot = Pilot(View(g, "イツキ"))
    while not g.deliveries:
        g.step({"イツキ": pilot.chore()})
    assert g.ledger_counts() == {} and g.crow_goods() == 1
    text = "\n".join(to_dusk(g).facts())
    assert "納められた品は なし。ほかに、カラスが運んできた品が 1 つ" in text


def test_village_can_win_with_the_help_of_crows(make_game):
    g = make_game(roles={"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager"}, chores=1, day_seconds=900)
    strike(g)
    pilot = Pilot(View(g, "イツキ"))
    for n in ("カエデ", "シオン"):
        g.players[n].chores[0].stage = "done"
        g.deliveries.append({"tick": g.tick, "who": n, "item": "", "crow": False})
    while g.phase == "day":
        g.step({"イツキ": pilot.chore()})
    assert (g.winner, g.win_reason) == ("villager", "chores")


def test_records_after_death_are_marked(make_game):
    g = fallen(make_game)
    run(g, 20)
    m = g.memories["イツキ"]
    assert "アキラに襲われて死んだ" in m.log()
    after = [e for e in m.entries if e.get("crow")]
    assert after and all("カラス・" in m.line(e) for e in after)
    assert not any(e.get("crow") for e in m.entries if e["kind"] == "dead")


def test_bands():
    assert [band_of(t) for t in (480, 639, 640, 799, 800, 960)] == ["朝のうち", "朝のうち", "昼ごろ", "昼ごろ", "夕方", "夕方"]


def test_bands_left_shrink_through_the_day(make_game):
    g = fallen(make_game)
    v = View(g, "イツキ")
    assert bands_left(v) == ["朝のうち", "昼ごろ", "夕方"]
    run(g, 60 * 20 // 2)
    assert bands_left(v) == ["昼ごろ", "夕方"]


def test_bot_games_use_crows_and_record_them(tmp_path):
    caws = mimics = 0
    for seed in range(4):
        s = Session(make_config({**V1, "crow_caw": True, "crow_mimic": True}), seed=seed, run_dir=tmp_path / str(seed) if seed == 0 else None)
        r = s.run()
        caws, mimics = caws + r["caws"], mimics + r["mimics"]
        assert r["chores_by_crows"] == sum(d["crow"] for d in s.game.deliveries)
        for e in s.log:
            if e["kind"] == "caw":
                assert e["who"] == (e["who"] if e["mimic"] else s.game.caller) and s.game.players[e["who"]].is_wolf == e["mimic"]
    assert caws
    frames = [json.loads(x) for x in (tmp_path / "0" / "system" / "frames.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(p[4] == 4 and p[3] == 0 for f in frames for p in f["p"])       # 再生でも、カラスが見える


# ── LLM と、人間の画面 ──
def test_llm_crow_is_asked_only_where_to_caw(tmp_path):
    from .fake_llm import FakeLlm
    from .test_llm import calls, play
    seen = []
    with FakeLlm() as f:
        for seed in range(1, 4):
            s = play(f.url, tmp_path / str(seed), seed=seed, players=6, day_seconds=60, max_days=3, crow_caw=True)
            s.run()
            log = calls(tmp_path / str(seed))
            for n, rows in log.items():
                died = next((e["tick"] for e in s.log if e["kind"] == "kill" and e["victim"] == n), None)
                if died is None:
                    continue
                late = [r for r in rows if r["tick"] > died]
                assert {r["kind"] for r in late} <= {"crow"}                    # 支度の判断には、LLM を呼ばない
                assert len({(r["day"], r["no"]) for r in late}) == len({r["day"] for r in late})      # 1 日 1 回
                seen += late
    assert seen and all("もう死んだ" in r["user"] and "{{" not in r["user"] for r in seen)


def test_llm_mimic_prompt_states_the_rule_and_does_not_teach_lying(make_game):
    from fuyugomori.players.llm import LlmSettings, llm_factory
    from .fake_llm import FakeLlm
    g = fallen(make_game)
    to_dusk(g)
    g.close_meeting("ヒナタ")
    with FakeLlm() as f:
        c = llm_factory("all", LlmSettings(base_url=f.url))(View(g, "ヒナタ"))
        while not c.view._g.caws and g.phase == "day":
            cmd = c.act()
            while not c.ready():
                pass
            g.step({"ヒナタ": cmd})
    user = f.seen[-1]["messages"][-1]["content"]
    assert len(f.seen) == 1 and "人狼のヒナタだった" in user and "仲間の人狼はアキラ" in user and "{{" not in user and "[[" not in user
    assert g.caws[True]["who"] == "ヒナタ"                                      # 決めた方面まで飛んで、鳴きまねをした
    assert not [w for w in ("だま", "騙", "惑わ", "濡れ衣", "なすりつけ", "疑いを") if w in user]


def test_dead_player_becomes_a_crow_and_sees_no_roles(table):                  # noqa: F811
    t = table(day_seconds=60, players=5, wolves=1, caw_same_day=True, crow_caw=True)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(9.1)
    g = t.room.session.game
    w = next(n for n, p in g.players.items() if p.is_wolf)
    t.room.session.controllers[w].act = lambda: Command(act="attack")
    g.players[w].cooldown = 0
    g.players[w].x, g.players[w].y = g.players["アキラ"].x + .5, g.players["アキラ"].y
    t.run(.2)
    k = t.last(a, "kill")
    assert k["you"] and k["crow"] and k["caller"] and k["by"] == w
    t.run(1)
    s = t.last(a, "snap")
    assert s["me"]["crow"] and s["me"]["voice"] == "caw" and s["near"]["caw"]
    assert not t.last(a, "roles") and not t.last(a, "frame")
    t.send(a, "act", act="caw")
    t.run(.2)
    assert t.last(a, "caw")["mimic"] is False and not t.last(a, "snap")["near"]["caw"]


def test_the_screen_says_when_the_crow_can_caw(table):                          # noqa: F811
    t = table(day_seconds=30, players=5, wolves=1, first_cooldown_seconds=25, crow_caw=True)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(9.1)
    g = t.room.session.game
    p = g.players["アキラ"]
    p.alive, p.fate = False, "killed"
    g._become_crow(p)
    t.run(.2)
    s = t.last(a, "snap")
    assert s["me"]["voice"] == "caw" and s["me"]["tomorrow"] and not s["near"]["caw"]
    p.fell_day = 0                                                             # 次の日になったのと同じ
    t.run(.2)
    s = t.last(a, "snap")
    assert not s["me"]["tomorrow"] and s["near"]["caw"]


def test_a_crow_left_alone_works_by_itself(table):                             # noqa: F811
    t = table(day_seconds=90, players=5, wolves=1, first_cooldown_seconds=80)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(9.1)
    g = t.room.session.game
    p = g.players["アキラ"]
    p.alive, p.fate = False, "killed"
    g._become_crow(p)
    t.run(5)
    assert not t.last(a, "snap")["me"]["auto"] and not p.moving
    t.run(8)
    assert t.last(a, "snap")["me"]["auto"] and (p.moving or p.work)
    t.send(a, "input", mx=1, my=0)
    t.run(.2)
    assert not t.last(a, "snap")["me"]["auto"] and p.work is None              # 動かせば、すぐ本人に戻る
