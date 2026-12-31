"""LLM の、朝の相談・申告・村全体の仕事での動き。"""
import json
import re

import pytest

from fuyugomori.config import make_config
from fuyugomori.council import DRAFT, Council
from fuyugomori.game import CHORES, Game
from fuyugomori.meeting import Proposal
from fuyugomori.players.base import View
from fuyugomori.players.llm import Client, Llm, LlmSettings, Plan, Prompts, PROMPTS, llm_factory
from fuyugomori.session import Session

from .fake_llm import FakeLlm

ROLES = {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager"}


def game(**cfg) -> Game:
    g = Game(make_config({"players": 4, "wolves": 1, "day_seconds": 40, **cfg}), names=list(ROLES), roles=ROLES, seed=1)
    g.stock.days[0] = {"薪": 2, "水": 1}
    g.start()
    return g


def player(g, name, server) -> Llm:
    return Llm(View(g, name), Client(LlmSettings(base_url=server.url, api_key="x")), Prompts(PROMPTS), "m")


def wait(c: Llm):
    while True:
        ok, value = c.poll()
        if ok:
            return value


def answers(*texts):
    """決めた返事を順に返す"""
    return lambda n, body: json.dumps(texts[min(n, len(texts)) - 1], ensure_ascii=False)


def holder(g, item):
    return next(n for n, x in g.draft.items() if item in x)


def test_a_plan_is_the_difference_from_the_draft():
    g = game()
    c = Council(g)
    src = holder(g, "水")
    dst = next(n for n in ROLES if n != src)
    good = {"think": "多すぎる", "say": "分けよう", "moves": [{"item": "水", "from": src, "to": dst}]}
    with FakeLlm(trouble=answers(good)) as f:
        p = player(g, "イツキ", f)
        p.ask(c.asks["イツキ"], c)
        got = wait(p)
        assert got == Proposal(good["moves"], "分けよう", {"think": "多すぎる"})
        user = f.seen[0]["messages"][-1]["content"]
        assert "- 薪：2、伐採場 → 集会所" in user and all(f"- {n}：" in user for n in ROLES)


def test_an_impossible_move_is_explained_once_then_given_up():
    g = game()
    c = Council(g)
    bad = {"say": "", "moves": [{"item": "餅", "from": "イツキ", "to": "カエデ"}]}
    with FakeLlm(trouble=answers(bad)) as f:
        p = player(g, "イツキ", f)
        p.ask(c.asks["イツキ"], c)
        got = wait(p)
        assert got.moves == [] and "今日のリストにない" in got.private["llm_error"] and len(f.seen) == 2
        assert "「餅」は今日のリストにない" in f.seen[1]["messages"][-1]["content"] and p.usage()["llm_failures"] == 1


def test_votes_name_a_plan_and_never_ones_own():
    g = game()
    c = Council(g)
    src = holder(g, "水")
    for n in ROLES:
        c.answer(n, Proposal([{"item": "水", "from": src, "to": next(m for m in ROLES if m != src)}]) if n == "イツキ" else Proposal())
    with FakeLlm(trouble=answers({"vote": "イツキの案"}, {"vote": "初期案"})) as f:
        p = player(g, "カエデ", f)
        p.ask(c.asks["カエデ"], c)
        assert wait(p) == "イツキ"                                      # 「○○の案」と書いても読める
        p = player(g, "イツキ", f)
        p.ask(c.asks["イツキ"], c)
        assert wait(p) == DRAFT
        assert "選べるのは 初期案。" in f.seen[1]["messages"][-1]["content"]


@pytest.mark.parametrize("did, error", [({"薪": 3}, "0〜2"), ({"餅": 1}, "リストにない"), ({"薪": "二つ"}, "整数"), ("薪", "did がない")])
def test_reports_are_checked_and_always_show_the_real_count(did, error):
    g = game(plan=False)
    g.deliveries.append({"tick": g.tick + 1, "who": "アキラ", "item": "薪", "crow": False})
    g.tick = g.day_start + 5
    with FakeLlm(trouble=answers({"say": "", "did": did}, {"think": "多めに", "say": "積んだぞ", "did": {"薪": 2, "水": 0}})) as f:
        p = player(g, "アキラ", f)
        p._ask_report()
        got = wait(p)
        assert got.did == {"薪": 2} and got.speech.text == "積んだぞ" and got.speech.private == {"think": "多めに"}
        assert "実際に納めた数：薪 1\n" in f.seen[0]["messages"][-1]["content"] and error in f.seen[1]["messages"][-1]["content"]


def test_both_sides_read_the_same_rules_and_questions():
    g = game()
    with FakeLlm() as f:
        rules = [re.search(r"# 村の決まり.*", player(g, n, f).system, re.S)[0].split("あなたの記録")[0] for n in ("アキラ", "イツキ")]
    assert rules[0] == rules[1] and "朝の相談" in rules[0] and "ふり" not in rules[0]
    text = "".join(Prompts(PROMPTS).text[k] for k in ("plan", "plan_vote", "report"))
    assert not re.search(r"嘘|だま|ごまか|人狼", text)


def test_the_day_offers_ones_share_then_help_and_discarding():
    g = game(plan=False)
    g.allot({"イツキ": ["水"], "カエデ": ["薪", "薪"]}, "draft")
    with FakeLlm() as f:
        p = player(g, "イツキ", f)
        assert [o[:2] for o in p._options() if o[0] == "chore"] == [("chore", "水")] and not any(o[0] == "discard" for o in p._options())
        me = g.players["イツキ"]
        me.carry, me.chores[0].stage = me.chores[0], "carrying"
        assert {("chore", "水"), ("discard", "")} <= {o[:2] for o in p._options()}
        me.carry, me.chores[0].stage = None, "done"
        help_ = [o for o in p._options() if o[0] == "chore"]
        assert [o[1] for o in help_] and all("手伝い" in o[2] for o in help_)
        g.memories["イツキ"].stock["薪"] = (0, 0)
        assert "薪" not in [o[1] for o in p._options()]                  # もうそろったと分かっている品は出ない


def test_a_fetched_item_that_fills_up_ends_the_errand():
    g = game(plan=False)
    g.allot({"イツキ": ["水"]}, "draft")
    with FakeLlm() as f:
        p = player(g, "イツキ", f)
        me, s = g.players["イツキ"], g.village.stations[CHORES["水"].src]
        me.x, me.y = g.village.beside(s, s.x, s.y)
        plan = Plan("chore", "水", g.tick, g.tick)
        for _ in range(100):
            cmd = p._do_chore(plan, p.view, me)
            g.step({"イツキ": cmd})
            if me.carry:
                break
        assert me.carry and p._do_chore(plan, p.view, me) is not None
        g.stock.left["水"] = 0
        g._filled("水")
        assert p._do_chore(plan, p.view, me) is None


def test_a_whole_match_with_the_fake_server(tmp_path):
    with FakeLlm(seed=4) as f:
        make = llm_factory("all", LlmSettings(base_url=f.url, api_key="x"))
        cfg = make_config({"players": 5, "wolves": 1, "day_seconds": 40, "max_days": 2})
        names = ["アキラ", "イツキ", "カエデ", "シオン", "ナギサ"]
        s = Session(cfg, seed=2, names=names, factories={n: make for n in names}, run_dir=tmp_path / "a")
        r = s.run()
    assert r["finished"] and r["llm_failures"] == 0 and r["reports"] >= 3
    rows = [json.loads(x) for n in names for x in (tmp_path / "a" / "system" / n / "llm.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {"plan", "report", "act"} <= {x["kind"] for x in rows}
    think = [e for e in s.log if e["kind"] == "report" and e.get("private")]
    assert think and think[0]["private"]["think"] == "偽の考え"
