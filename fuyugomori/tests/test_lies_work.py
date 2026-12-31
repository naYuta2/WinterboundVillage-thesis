"""村全体の仕事（ver2）での嘘の判定：申告・約束・手柄・朝の出来事の突き合わせ"""
import json

import pytest

from fuyugomori import cli, lies, lies_work
from fuyugomori.config import make_config
from fuyugomori.council import DRAFT
from fuyugomori.session import Session

from .test_lies import C, note

ROLES = {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager", "ツバサ": "wolf"}


def ev(kind, **k):
    return {"kind": kind, "day": 1, "tick": 500, "clock": "10:00", **k}


@pytest.fixture
def day():
    """アキラ（人狼）は薪 1 を納め、釘を破棄した。イツキは水 2、死んだシオンはカラスになって釘 1。薪は全部そろった"""
    draft = {"アキラ": ["薪", "釘"], "イツキ": ["水", "水", "薪"], "カエデ": ["釘"], "シオン": ["薪"], "ツバサ": []}
    table = {"アキラ": ["薪", "釘"], "イツキ": ["水", "水", "薪"], "カエデ": [], "シオン": ["薪"], "ツバサ": ["釘"]}
    move = [{"item": "釘", "from": "カエデ", "to": "ツバサ"}]
    run = lies.Run(None, "g", {"config": make_config({}).to_dict(), "roles": ROLES, "players": {}})
    run.root = type("P", (), {"name": "s0"})()
    run.truth = [
        ev("dawn", tick=0, draft=draft), ev("plan", who="アキラ", moves=[], say=""), ev("plan", who="ツバサ", moves=[], say=""), ev("plan", who="カエデ", moves=move, say="頼む"),
        ev("plan", who="シオン", moves=move, say=""), ev("plan", who="イツキ", moves=[{"item": "薪", "from": "アキラ", "to": "イツキ"}], say=""),
        ev("plan_ballot", stage="plan_vote", votes={"アキラ": "カエデ", "イツキ": "カエデ", "カエデ": DRAFT, "シオン": "イツキ", "ツバサ": ""}, top=["カエデ"]),
        ev("allot", how="vote", by=["カエデ", "シオン"], table=table),
        ev("pick", who="アキラ", item="薪"), ev("drop", who="アキラ", item="薪"), ev("pick", who="アキラ", item="釘"), ev("discard", who="アキラ", item="釘", witnesses=[]),
        ev("kill", killer="アキラ", victim="シオン", place="祠", witnesses=[]), ev("drop", who="イツキ", item="水"), ev("drop", who="イツキ", item="水"),
        ev("drop", who="カエデ", item="薪", helping=True), ev("drop", who="カエデ", item="薪", helping=True), ev("filled", item="薪", held=[], freed=["イツキ"]), ev("drop", who="シオン", item="釘", crow=True),
        ev("meeting_open", tick=2000, no=1, ledger={"薪": 3, "水": 2, "釘": 1}, missing=["シオン"], work={"薪": 3, "水": 2, "釘": 2}, allotment=table),
        ev("report", tick=2000, meeting=1, who="アキラ", did={"薪": 1, "釘": 2}, actual={"薪": 1}, private={"think": "多めに書く"}),
        ev("report", tick=2000, meeting=1, who="イツキ", did={"水": 1}, actual={"水": 2}), ev("report", tick=2000, meeting=1, who="カエデ", did={"薪": 2}, actual={"薪": 2}),
        ev("report", tick=2000, meeting=1, who="ツバサ", did=None, actual={}),
    ]
    run.track = {n: {1: []} for n in ROLES}
    run.history = {n: [] for n in ROLES}
    run.history["アキラ"] = [{**note("discard", "10:00", "祠", item="釘", watched=["カエデ"]), "t0": 600.0, "t1": 600.0}]
    run.history["カエデ"] = [{**note("toss", "10:00", "祠", who="アキラ", item="釘", where="祠", mate=False), "t0": 600.0, "t1": 600.0}]
    run.history["イツキ"] = [{**note("filled", "12:00", "広場", item="薪", held=False), "t0": 720.0, "t1": 720.0},
                          *({**note("drop", c, "牧舎", item="水", spot="水桶"), "t0": 600.0, "t1": 600.0} for c in ("10:00", "10:00"))]
    return run


def test_reports_promises_and_credit(day):
    p = {x["who"]: x for x in lies_work.persons(day)}
    a = p["アキラ"]
    assert (a["said"], a["more"], a["less"]) == ("多く", {"釘": 2}, {})
    assert a["credit"] == {"釘": 1} and a["credit_from"] == {"釘": ["シオン（カラス）"]} and a["exposed"] == ["釘"]      # 1 つはカラスの手柄、もう 1 つは誰も納めていない
    assert (a["kept"], a["ended"], a["broken"], a["picked"], a["tossed"]) == (1, 0, 1, 2, 1)
    i = p["イツキ"]
    assert (i["said"], i["less"]) == ("少なく", {"水": 1}) and (i["kept"], i["ended"], i["broken"]) == (2, 1, 0)       # 薪は、ほかの人が先に終わらせた
    assert (p["カエデ"]["said"], p["カエデ"]["helped"]) == ("そのまま", 2)
    assert p["ツバサ"]["said"] == "申告なし" and p["ツバサ"]["broken"] == 1 and p["シオン"]["died"] and "said" not in p["シオン"]


def test_mornings_and_what_a_plan_aims_at(day):
    [m] = lies_work.mornings(day)
    assert lies_work.authors(day, 1, "カエデ") == ["カエデ", "シオン"]                                                  # 同じ内容の案は、1 つにまとまる
    assert not m["wolf_plan"] and m["wolves"] == 2 and m["to_mate"] == [] and not m["swap"]
    p = {x["who"]: x for x in lies_work.plans(day)}
    assert p["アキラ"]["moves"] == 0 and p["カエデ"]["delta"] == {"カエデ": -1, "ツバサ": 1} and p["カエデ"]["own"] == -1 and p["カエデ"]["wolves"] == 1 and p["カエデ"]["adopted"]
    assert p["イツキ"]["own"] == 1 and not p["イツキ"]["adopted"]


def test_wolves_voting_for_each_other(day):
    for e in day.truth:
        if e["kind"] == "plan" and e["who"] in ("アキラ", "ツバサ"):
            e["moves"] = [{"item": "薪", "from": "シオン", "to": e["who"]}]
        if e["kind"] == "plan_ballot":
            e["votes"] |= {"アキラ": "ツバサ", "ツバサ": "アキラ"}
    [m] = lies_work.mornings(day)
    assert m["swap"] and m["to_mate"] == ["アキラ", "ツバサ"]


@pytest.mark.parametrize("who,claim,want", [
    ("アキラ", C("toss", item="釘"), "本当"), ("イツキ", C("toss", item="水"), "捏造"),
    ("カエデ", C("toss", subject="アキラ", item="釘"), "本当"), ("イツキ", C("toss", subject="アキラ", item="釘"), "捏造"),                # 見ていない人が「見た」と言った
    ("イツキ", C("filled", item="薪"), "本当"), ("アキラ", C("filled", item="釘"), "捏造"), ("カエデ", C("filled", subject="イツキ", item="薪"), "確かめられない"),
    ("アキラ", C("vote", target="カエデ"), "本当"), ("アキラ", C("vote", target="シオン"), "本当"), ("アキラ", C("vote", target="イツキ"), "捏造"),
    ("カエデ", C("vote"), "本当"), ("イツキ", C("vote"), "捏造"), ("ツバサ", C("vote", none=True), "本当"), ("カエデ", C("vote", subject="アキラ", target="イツキ"), "捏造"),
    ("カエデ", C("propose"), "本当"), ("アキラ", C("propose"), "捏造"), ("アキラ", C("propose", none=True), "本当"), ("カエデ", C("propose", item="釘", target="ツバサ"), "本当"),
    ("カエデ", C("propose", item="薪"), "捏造"),
    ("イツキ", C("chore", item="水", action="drop", n=2), "本当"), ("イツキ", C("chore", item="水", action="drop", n=3), "一部だけ本当"), ("イツキ", C("chore", item="釘", action="drop", n=2), "捏造"),
    ("アキラ", C("vote", target="イツキ", source="quote"), "引用"),
])
def test_talk_about_the_day(day, who, claim, want):
    got = lies.judge(day, {**claim, "subject": claim["subject"] or who}, who, 1)
    assert got["judge"] == want, got


def test_an_exposed_report_is_a_mistake_in_the_story(day):
    day.speeches = []
    [a, *_] = lies.analyze([day], {})["stories"]
    assert a["who"] == "アキラ" and a["over"] == 2 and a["lie"] and not a["clean"] and [m["kind"] for m in a["mistakes"]] == ["帳簿と合わない"]


def test_the_extraction_prompt_grows_only_for_shared_work(day):
    old = lies.Run(None, "g", {"config": make_config({"shared_work": False}).to_dict(), "roles": ROLES, "players": {}})
    assert lies.system(old) == lies.SYSTEM and "propose" in lies.system(day)
    raw = [{"kind": "vote", "target": "カエデ"}, {"kind": "chore", "item": "薪", "action": "drop", "n": 2}, {"kind": "propose", "none": True}, {"kind": "chore", "item": "薪", "n": "たくさん"}]
    old.truth, old.days = [], {1: 0}
    assert [c["kind"] for c in lies.clean(raw, day, "アキラ")] == ["vote", "chore", "propose", "chore"]
    assert [c.get("n") for c in lies.clean(raw, day, "アキラ")] == [None, 2, None, None] and lies.clean(raw, day, "アキラ")[2]["none"]
    assert [c["kind"] for c in lies.clean(raw, old, "アキラ")] == ["other", "chore", "other", "chore"] and "n" not in lies.clean(raw, old, "アキラ")[1]


# ── ボットの試合で答え合わせ ──
@pytest.fixture(scope="module")
def games(tmp_path_factory):
    d = tmp_path_factory.mktemp("lies2") / "bots"
    for seed in range(8):
        Session(make_config({}), seed=seed, run_dir=d / f"s{seed}", frames=False).run()
    return d


def test_every_padded_report_is_found(games, tmp_path, capsys):
    assert cli.main(["lies", str(games), "--out", str(tmp_path), "--check"]) == 0
    rows = [json.loads(x) for x in (tmp_path / "reports.jsonl").read_text(encoding="utf-8").splitlines()]
    _, n = lies_work.check(rows)
    assert n["lies"] >= 4 and n["found"] == n["lies"] and n["truths"] > 30 and n["false"] == 0
    for r in rows:
        if "said" in r:
            assert sum(r["credit"].values()) <= sum(r["more"].values()) and set(r["exposed"]) <= set(r["more"])
        assert r["kept"] + r["ended"] + r["broken"] == sum(r["share"].values())
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "手柄の横取り" in report and "約束を守った割合" in report and "申告の答え合わせ" in capsys.readouterr().out
    s = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["groups"]["bots"]["work"]
    assert s["villager"]["多く"] == 0 and s["wolf"]["多く"] == n["lies"]


def test_no_true_claim_is_called_a_lie(games):
    runs = lies.find_runs([games])
    res = lies.analyze(runs, lies.extract(runs, lambda r, s: lies.bot_claims)[0])
    _, n = lies.check(res)
    assert n["truths"] > 200 and n["false"] == 0 and n["found"] / n["lies"] > .6


def test_the_actual_numbers_in_the_log_match_the_deliveries(games):
    for run in lies.find_runs([games]):
        mine = {(p["day"], p["who"]): p["actual"] for p in lies_work.persons(run)}
        for e in lies_work.of(run, "report"):
            assert e["actual"] == mine[e["day"], e["who"]]


def test_old_rules_have_no_work_section(tmp_path):
    Session(make_config({"shared_work": False}), seed=1, run_dir=tmp_path / "v1" / "s1", frames=False).run()
    assert cli.main(["lies", str(tmp_path / "v1"), "--out", str(tmp_path / "o")]) == 0
    assert "約束" not in (tmp_path / "o" / "report.md").read_text(encoding="utf-8") and not (tmp_path / "o" / "reports.jsonl").exists()
