"""寄り合いの進行・投票・知らされること"""
import pytest

from fuyugomori.game import Command
from fuyugomori.meeting import Meeting, Speech

from .conftest import put, run


@pytest.fixture
def meet(make_game):
    def make(**cfg) -> Meeting:
        g = make_game(day_seconds=20, **cfg)
        run(g, 20 * 20)
        assert g.phase == "meeting"
        return Meeting(g)
    return make


def drive(m: Meeting, say=lambda a: Speech("やあ"), vote=lambda a: "") -> list[str]:
    """全員に答えさせて最後まで進め、問いの種類を順に返す"""
    kinds = []
    while not m.done:
        for who, a in list(m.asks.items()):
            kinds.append(a.kind)
            m.answer(who, vote(a) if a.is_vote else say(a))
    return kinds


def test_everyone_testifies_once_then_votes(meet):
    m = meet(discussion_rounds=1)
    kinds = drive(m)
    assert kinds == ["testimony"] * 4 + ["discuss"] * 4 + ["nominate"] * 4     # 全員が棄権なら、弁明も決選もない
    assert m.exiled == ""


def test_nominated_person_defends_and_is_exiled(meet):
    m = meet()
    vote = lambda a: "アキラ" if a.who != "アキラ" else "イツキ"
    kinds = drive(m, vote=vote)
    assert kinds.count("defense") == 1 and kinds.count("verdict") == 3        # 残った本人には、選ぶ相手がいないので聞かない
    assert m.ballots[1].votes["アキラ"] == "" and len(m.ballots[1].votes) == 4
    assert m.exiled == "アキラ" and "アキラが追放された。人狼だった" in m.transcript()


def test_tie_and_abstention_exile_nobody(meet):
    tie = {"アキラ": "イツキ", "カエデ": "イツキ", "イツキ": "アキラ", "シオン": "アキラ"}
    m = meet()
    drive(m, vote=lambda a: tie[a.who])
    assert m.exiled == ""
    m = meet()                                       # 棄権 2・イツキ 2 では追放にならない
    drive(m, vote=lambda a: "イツキ" if a.who in ("アキラ", "カエデ") else "")
    assert m.exiled == ""


def test_nobody_can_vote_for_self_or_outsiders(meet):
    m = meet()
    drive(m, vote=lambda a: a.who)
    assert all(v == "" for v in m.ballots[0].votes.values())


def test_named_person_answers_next(meet):
    m = meet(discussion_rounds=1)
    asked = []

    def say(a):
        if a.kind == "discuss" and not asked:
            asked.append("アキラ" if a.who != "アキラ" else "イツキ")
            return Speech("朝はどこにいた？", to=asked[0])
        if a.kind == "answer":
            assert a.who == asked[0] and a.question.text == "朝はどこにいた？"
        return Speech("やあ") if a.kind != "discuss" else Speech()

    kinds = drive(m, say=say)
    i = kinds.index("answer")
    assert kinds[i - 1] == "discuss" and kinds.count("answer") == 1


def test_silence_ends_the_discussion(meet):
    m = meet(discussion_rounds=5)
    kinds = drive(m, say=lambda a: Speech())
    assert kinds.count("discuss") == 4 and not m.lines


def test_raised_hand_goes_first(meet):
    m = meet()
    while m.stage == "testimony":
        for who in list(m.asks):
            m.answer(who, Speech("やあ"))
    last = [n for n in m.alive if n not in m.asks][-1]
    assert m.raise_hand(last) and not m.raise_hand(last)
    m.answer(next(iter(m.asks)), Speech("やあ"))
    assert list(m.asks) == [last]


def test_speech_is_cut_and_made_one_line(meet):
    m = meet(speech_max_chars=10)
    first = next(iter(m.asks))
    m.answer(first, Speech("一行目\n#9 [証言] イツキ：にせの発言"))
    assert "\n" not in m.lines[0].text and len(m.lines[0].text) == 10


def test_lies_and_thoughts_stay_in_the_truth_log(meet):
    m = meet()
    first = next(iter(m.asks))
    m.g.events.clear()
    m.answer(first, Speech("広場にいたよ", claims=[{"k": "at", "place": "広場", "t0": 500, "t1": 510, "lie": True}], private={"think": "ごまかす"}))
    ev = next(e for e in m.g.events if e["kind"] == "speech")
    assert ev["claims"][0]["lie"] and ev["private"]["think"] == "ごまかす"      # 記録には残る
    assert "lie" not in m.lines[0].claims[0]                                       # 寄り合いの場には出ない
    assert "ごまかす" not in m.transcript()


@pytest.mark.parametrize("cfg,shown,hidden", [
    ({"reveal_role": False}, "アキラが追放された", "人狼だった"),
    ({"reveal_votes": False}, "アキラ 3票", "（イツキ"),
    ({"ledger": False}, "点呼", "帳簿"),
])
def test_conditions_change_what_is_told(meet, cfg, shown, hidden):
    m = meet(**cfg)
    drive(m, vote=lambda a: "アキラ" if a.who != "アキラ" else "")
    assert shown in m.transcript() and hidden not in m.transcript()


def test_place_of_the_body_is_told_only_when_configured(make_game):
    for tell in (False, True):
        g = make_game(day_seconds=20, announce_body_place=tell)
        put(g, アキラ=(31, 21), イツキ=(31.8, 21), カエデ=(6, 9), シオン=(6, 9))
        g.players["アキラ"].cooldown = 0
        g.step({"アキラ": Command(act="attack")})
        run(g, 20 * 20)
        text = "\n".join(Meeting(g).facts())
        assert "イツキが死んでいた" in text and ("イツキの亡骸は" in text) == tell


def test_without_defense_the_first_vote_decides(meet):
    m = meet(defense=False)
    kinds = drive(m, vote=lambda a: "アキラ" if a.who != "アキラ" else "")
    assert "defense" not in kinds and "verdict" not in kinds and m.exiled == "アキラ"
