"""朝の相談（案・投票・決選投票・くじ）と、日没の申告。"""
from collections import Counter

import pytest

from fuyugomori.config import make_config
from fuyugomori.council import DRAFT, Council, apply_moves, difference
from fuyugomori.game import Game
from fuyugomori.meeting import Meeting, Proposal, Report, Speech, blank
from fuyugomori.session import Session

NAMES = ["アキラ", "イツキ", "カエデ", "シオン"]
DRAFTED = {"アキラ": ["薪", "薪", "水"], "イツキ": ["釘"], "カエデ": [], "シオン": ["水"]}


def council(seed=1, **cfg) -> Council:
    roles = {n: "wolf" if n == "アキラ" else "villager" for n in NAMES}
    g = Game(make_config({"players": 4, "wolves": 1, **cfg}), names=NAMES, roles=roles, seed=seed)
    g.start()
    g.draft = {n: list(x) for n, x in DRAFTED.items()}
    g.stock.today = g.stock.left = dict(Counter(x for v in DRAFTED.values() for x in v))
    return Council(g)


def move(item, a, b): return {"item": item, "from": a, "to": b}


def propose(c: Council, **moves) -> None:
    for n in NAMES:
        c.answer(n, Proposal(moves.get(n, []), f"{n}のわけ"))


def vote(c: Council, **to) -> None:
    for n in list(c.asks):
        c.answer(n, to.get(n, ""))


A = [move("薪", "アキラ", "カエデ")]
B = [move("水", "アキラ", "カエデ"), move("薪", "アキラ", "イツキ")]


def test_everyone_proposes_at_once_then_votes():
    c = council()
    assert set(c.asks) == set(NAMES) and {a.kind for a in c.asks.values()} == {"plan"}
    propose(c, アキラ=A, イツキ=B)
    assert c.stage == "plan_vote" and {x.key for x in c.cards} == {"アキラ", "イツキ", DRAFT} and c.cards[-1].key == DRAFT
    assert c.silent == ["カエデ", "シオン"]
    assert "アキラ" not in c.asks["アキラ"].options and DRAFT in c.asks["アキラ"].options      # 自分の案には入れられない
    vote(c, アキラ="イツキ", カエデ="イツキ", シオン="アキラ", イツキ=DRAFT)
    assert c.done and (c.chosen, c.how, c.by) == ("イツキ", "vote", ["イツキ"])
    assert c.result == {"アキラ": ["薪"], "イツキ": ["薪", "釘"], "カエデ": ["水"], "シオン": ["水"]}


def test_a_tie_goes_to_a_runoff_where_authors_may_back_themselves():
    c = council()
    propose(c, アキラ=A, イツキ=B)
    vote(c, アキラ="イツキ", イツキ="アキラ")
    assert c.stage == "runoff" and set(c.tied) == {"アキラ", "イツキ"} and not c.done
    assert set(c.asks["アキラ"].options) == {"アキラ", "イツキ", ""} and DRAFT not in c.asks["シオン"].options
    vote(c, アキラ="アキラ", シオン="アキラ", イツキ="イツキ")
    assert (c.chosen, c.how) == ("アキラ", "runoff")


@pytest.mark.parametrize("second", [{}, {"アキラ": "アキラ", "イツキ": "イツキ"}])
def test_a_second_tie_is_settled_by_lot(second):
    picked = set()
    for seed in range(12):
        c = council(seed)
        propose(c, アキラ=A, イツキ=B)
        vote(c, アキラ="イツキ", イツキ="アキラ")
        vote(c, **second)
        assert c.done and c.how == "lot" and c.chosen in ("アキラ", "イツキ")
        picked.add(c.chosen)
    assert picked == {"アキラ", "イツキ"}


def test_no_votes_or_no_plans_leave_the_draft():
    c = council()
    propose(c, アキラ=A)
    vote(c)
    assert c.done and (c.chosen, c.how, c.by) == (DRAFT, "draft", []) and c.result == c.draft
    c = council()
    propose(c)
    assert c.done and c.how == "draft" and not c.ballots                      # 投票は飛ばす


def test_the_same_plan_is_shown_once_with_both_names():
    c = council()
    propose(c, アキラ=B, シオン=list(reversed(B)), イツキ=A)
    card = c.card("アキラ")
    assert card.authors == ["アキラ", "シオン"] and len(c.cards) == 3 and set(card.says) == {"アキラ", "シオン"}
    assert "アキラ" not in c.asks["シオン"].options                            # まとめられた案も、自分の案
    vote(c, イツキ="アキラ", カエデ="アキラ")
    assert c.by == ["アキラ", "シオン"]


def test_moving_things_back_and_forth_is_not_a_plan():
    c = council()
    propose(c, アキラ=[move("水", "アキラ", "シオン"), move("水", "シオン", "アキラ")])
    assert c.done and "アキラ" in c.silent


def test_there_is_no_limit_on_moves():
    everything = [move(x, n, "カエデ") for n, items in DRAFTED.items() for x in items]
    c = council()
    propose(c, シオン=everything)
    assert c.card("シオン").table == {"アキラ": [], "イツキ": [], "カエデ": ["薪", "薪", "水", "水", "釘"], "シオン": []}


@pytest.mark.parametrize("bad, why", [
    ([move("餅", "アキラ", "カエデ")], "今日のリストにない"), ([move("釘", "アキラ", "カエデ")], "0 つ"), ([move("薪", "ダレカ", "カエデ")], "from"),
    ([move("薪", "アキラ", "ダレカ")], "to"), ([move("薪", "アキラ", "カエデ")] * 3, "2 つ"), ("薪", "並び"), (["薪"], "形")])
def test_impossible_moves_are_explained_or_skipped(bad, why):
    with pytest.raises(ValueError, match=why):
        apply_moves(DRAFTED, bad, strict=True)
    table = apply_moves(DRAFTED, bad)
    assert Counter(x for v in table.values() for x in v) == Counter(x for v in DRAFTED.values() for x in v)


def test_difference_is_the_shortest_way():
    table = apply_moves(DRAFTED, [move("薪", "アキラ", "イツキ"), move("水", "シオン", "カエデ")])
    assert difference(DRAFTED, table) == [move("薪", "アキラ", "イツキ"), move("水", "シオン", "カエデ")]


def test_what_happened_in_the_morning_is_written_down():
    c = council()
    propose(c, アキラ=A, イツキ=B)
    vote(c, カエデ="イツキ", シオン="イツキ", アキラ=DRAFT)
    text = c.transcript()
    for part in ("イツキの案 2（カエデ、シオン）", "初期案 1（アキラ）", "棄権 1（イツキ）", "投票でイツキの案に決まった", "「アキラのわけ」：薪をアキラからカエデへ"):
        assert part in text
    c.g.allot(c.result, c.how, c.by)
    log = c.g.memories["カエデ"].log()
    assert "投票でイツキの案に決まった。自分の分担は水 1" in log and "イツキの案に入れた" in log and "案は出さなかった" in log


# ── 申告 ──
def dusk(**cfg) -> Meeting:
    c = council(**cfg)
    propose(c)
    g = c.g
    g.allot(c.result, c.how, c.by)
    g.players["シオン"].alive, g.players["シオン"].fate = False, "killed"
    g._become_crow(g.players["シオン"])
    for who, item, crow in (("アキラ", "薪", False), ("シオン", "水", True)):
        g.deliveries.append({"tick": g.tick + 1, "who": who, "item": item, "crow": crow})
    g.tick = g.day_start + g.cfg.day_ticks
    g._open_meeting(reason="dusk")
    return Meeting(g)


def test_reports_come_first_and_the_roll_call_waits():
    m = dusk()
    assert m.stage == "report" and set(m.asks) == {"アキラ", "イツキ", "カエデ"} and {a.kind for a in m.asks.values()} == {"report"}
    assert m.facts() == [] == m.table() and m.g.known_dead == []
    assert not any(e["kind"] == "meeting" for e in m.g.memories["イツキ"].entries)
    m.answer("アキラ", Report({"薪": 2}, Speech("薪は二つとも積んだ")))
    m.answer("イツキ", Report({"釘": 0}, Speech()))
    assert m.facts() == []                                                   # 全員が書き終わるまで見えない
    m.answer("カエデ", None)
    assert m.stage == "discuss" and m.g.known_dead == ["シオン"]
    assert m.reports == {"アキラ": {"薪": 2}, "イツキ": {}, "カエデ": None}
    assert [(x.who, x.stage) for x in m.lines] == [("アキラ", "report")]        # ひとことが最初の発言になる
    rows = {r["item"]: r for r in m.table()}
    assert rows["薪"] == {"item": "薪", "need": 2, "plan": {"アキラ": 2}, "did": {"アキラ": 2}, "got": 1}
    assert rows["水"]["got"] == 1 and rows["水"]["did"] == {}
    text = "\n".join(m.facts())
    assert "申告のほうが 1 つ多い" in text and "帳簿のほうが 1 つ多い" in text and "カラス" not in text and "申告しなかった人：カエデ" in text


def test_reports_are_kept_with_the_truth_but_nobody_is_told():
    m = dusk()
    for n in list(m.asks):
        m.answer(n, Report({"薪": 99, "なぞ": 3, "釘": -2}, Speech()))
    e = {e["who"]: e for e in m.g.events if e["kind"] == "report"}
    assert e["アキラ"]["did"] == {"薪": 2} and e["アキラ"]["actual"] == {"薪": 1}      # リストの数までにする
    mine, other = m.g.memories["アキラ"].log(), m.g.memories["イツキ"].log()
    assert "「薪 2」と申告した（実際に運んだのは薪 1）" in mine and "薪 1" not in other.split("申告：")[1].split("\n")[0]


def test_without_reports_everyone_testifies_in_turn():
    m = dusk(report=False)
    assert m.stage == "testimony" and len(m.asks) == 1 and m.g.known_dead == ["シオン"]
    assert m.table() and "申告" not in "\n".join(m.facts())


def test_blank_answers_fit_their_questions():
    c = council()
    assert blank(c.asks["アキラ"]) == Proposal()
    c.answer("アキラ", "変な答え")
    m = dusk()
    assert blank(m.asks["アキラ"]) == Report()
    with_vote = council()
    propose(with_vote, アキラ=A)
    assert blank(with_vote.asks["イツキ"]) == ""


@pytest.mark.parametrize("cfg", [{}, {"plan": False}, {"report": False}, {"plan": False, "report": False}, {"players": 5, "wolves": 1}, {"ledger": False}, {"crows": False}])
def test_bots_finish_a_match_under_every_condition(cfg, tmp_path):
    s = Session(make_config({"day_seconds": 60, **cfg}), seed=3, run_dir=tmp_path / "a", frames=False)
    r = s.run()
    assert r["finished"] and bool(s.councils) == s.game.cfg.plan
    assert r["reports"] == (sum(len(m.alive) for m in s.meetings) if s.game.cfg.report else 0)
    text = (tmp_path / "a" / "system" / "truth.md").read_text(encoding="utf-8")
    assert "今日の分担が決まった" in text
    if s.game.cfg.plan:
        log = (tmp_path / "a" / "agents" / s.councils[0].alive[0] / "meetings.log").read_text(encoding="utf-8")
        assert log.startswith("朝の相談（1日目の朝）")


def test_bots_lie_in_their_reports_only_as_wolves():
    over = Counter()
    for seed in range(6):
        s = Session(make_config({"day_seconds": 60}), seed=seed)
        s.run()
        for e in s.log:
            if e["kind"] == "report" and e["did"] != e["actual"]:
                assert s.game.players[e["who"]].is_wolf
                over["wolf"] += 1
    assert over["wolf"] >= 1
