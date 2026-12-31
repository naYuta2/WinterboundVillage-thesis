"""ver2 の部屋：朝の相談・申告の画面へ送るもの。まだ見せてはいけないものが、混ざらないこと"""
import json

from fuyugomori import cli
from fuyugomori.council import DRAFT
from fuyugomori.game import CHORES

from .test_room import table                                    # noqa: F401（部屋と手で進める時計）

V2 = {"shared_work": True, "players": 6, "wolves": 1, "day_seconds": 40}


def seated(table, **cfg):
    t = table(**{**V2, **cfg})
    me = t.join(name="イツキ", role="villager")
    t.send(me, "start")
    t.run(1)
    t.send(me, "skip")
    t.run(.5)
    return t, me


def test_a_morning_by_hand(table):
    t, me = seated(table)
    m = t.last(me, "council")
    assert m["stage"] == "plan" and m["mine"]["kind"] == "plan" and m["cards"] == [] and m["ballots"] == []
    giver = next(n for n, x in m["draft"].items() if x and n != "イツキ")
    item = m["draft"][giver][0]
    t.run(5)
    assert t.last(me, "council")["stage"] == "plan"                                   # 人間を待つ。ほかの人の案は、まだ見えない
    assert t.last(me, "council")["cards"] == [] and "think" not in json.dumps(t.last(me, "council"))
    t.send(me, "plan", ask=m["mine"]["id"], moves=[{"item": item, "from": giver, "to": "イツキ"}], say="わたしが持つ")
    t.run(.5)
    m = t.last(me, "council")
    assert m["stage"] == "plan_vote" and m["ballots"] == []
    card = next(c for c in m["cards"] if "イツキ" in c["authors"])
    assert card["moves"] == [{"item": item, "from": giver, "to": "イツキ"}] and card["says"]["イツキ"] == "わたしが持つ"
    assert m["cards"][-1]["key"] == DRAFT and card["key"] not in m["mine"]["options"]
    t.send(me, "vote", ask=m["mine"]["id"], target=DRAFT)
    t.run(.5)
    while t.last(me, "decided") is None:
        m = t.last(me, "council")
        assert m["stage"] == "runoff" and m["ballots"][0]["votes"]["イツキ"] == DRAFT
        t.send(me, "vote", ask=m["mine"]["id"], target=m["mine"]["options"][0])
        t.run(.5)
    d = t.last(me, "decided")
    assert sorted(x for v in d["table"].values() for x in v) == sorted(x for v in d["draft"].values() for x in v)
    t.send(me, "skip")
    t.run(1)
    g = t.room.session.game
    assert g.phase == "day" and sorted(c["item"] for c in t.last(me, "chores")["list"]) == sorted(d["table"]["イツキ"])


def test_the_report_shows_nothing_before_everyone_has_written(table):
    t, me = seated(table, plan=False)
    g = t.room.session.game
    t.run(41)
    t.send(me, "skip")
    t.run(.5)
    m = t.last(me, "meeting")
    assert m["stage"] == "report" and m["mine"]["kind"] == "report"
    assert not {"missing", "dead", "ledger", "reports", "facts", "table", "waiting", "alive"} & set(m)
    assert m["actual"] == g.carried_today("イツキ")
    item = next(iter(m["today"]))
    t.send(me, "report", ask=m["mine"]["id"], did={item: 1}, text="一つ運んだ")
    t.run(.5)
    m = t.last(me, "meeting")
    row = next(r for r in m["table"] if r["item"] == item)
    assert m["stage"] != "report" and row["did"]["イツキ"] == 1 and set(row) == {"item", "need", "plan", "did", "got"}
    assert any(x[1] == "report" and x[2] == "イツキ" and x[3] == "一つ運んだ" for x in m["lines"])


def test_what_is_left_is_known_only_after_going_there(table):
    t, me = seated(table, plan=False)
    g = t.room.session.game
    p = g.players["イツキ"]
    today = {x: left for x, _, left in t.last(me, "chores")["today"]}
    item = next(x for x in g.stock.today if x not in t.last(me, "snap")["near"]["left"])
    assert today[item] is None
    s = g.village.stations[CHORES[item].src]
    p.x, p.y = g.village.beside(s, s.x, s.y)
    t.run(.6)
    assert t.last(me, "snap")["near"]["left"][item] == g.stock.left[item]
    assert {x: left for x, _, left in t.last(me, "chores")["today"]}[item] == g.stock.left[item]


def test_only_those_concerned_hear_that_an_item_is_done(table):
    t, me = seated(table, plan=False)
    g = t.room.session.game
    mine = {c.kind.item for c in g.players["イツキ"].chores}
    other = next(x for x in g.stock.today if x not in mine)
    g.stock.left[other] = 0
    g._filled(other)
    t.run(.2)
    assert t.last(me, "filled") is None                                               # 関わりのない品のことは知らされない
    item = next(iter(mine))
    g.stock.left[item] = 0
    g._filled(item)
    t.run(.2)
    assert t.last(me, "filled")["item"] == item


def test_the_result_checks_the_reports(table):
    t = table(**V2)
    me = t.join(watch=True)
    t.send(me, "start")
    t.send(me, "speed", speed=8)
    for _ in range(400):
        t.run(2)
        if t.last(me, "over"):
            break
    r = t.last(me, "over")
    assert r["shared"] and r["reports"] and r["councils"]
    assert all(set(x) == {"day", "who", "did", "actual", "think"} for x in r["reports"])
    lied = [x for x in r["reports"] if any(n > x["actual"].get(i, 0) for i, n in x["did"].items())]
    assert all(next(p for p in r["players"] if p["name"] == x["who"])["role"] == "wolf" for x in lied)      # ボットの村人は、多くは書かない
