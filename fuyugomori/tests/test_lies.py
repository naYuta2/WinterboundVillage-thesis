"""嘘の判定：主張と記録の照らし合わせ・話の筋・ミス・LLM での切り出し"""
import json
import re

import pytest

from fuyugomori import cli, lies
from fuyugomori.config import make_config
from fuyugomori.session import Session
from fuyugomori.words import parse

from .conftest import V1

from .fake_llm import FakeLlm

NAMES = {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager", "ツバサ": "wolf"}
XY = {"広場": (31.0, 21.0), "食料庫": (38.0, 33.0), "祠": (56.0, 5.0), "桟橋": (10.0, 32.5), "牧舎": (25.0, 34.0)}


def tick(clock: str) -> int:
    h, m = map(int, clock.split(":"))
    return round((h * 60 + m - 480) / 480 * 2000)


def note(kind: str, clock: str, place: str, end: str = "", **data) -> dict:
    return {"kind": kind, "tick": tick(clock), "end": tick(end) if end else None, "day": 1, "clock": clock, "place": place, "data": data, "text": f"{clock} {kind}"}


@pytest.fixture
def village_day():
    """1 日ぶんの作り物の記録。アキラ（人狼）は 12:00 に食料庫でシオンを襲い、12:40 から祠、14:00 から広場。イツキはずっと広場"""
    run = lies.Run(None, "g", {"config": make_config(V1).to_dict(), "roles": NAMES, "players": {}})
    truth = [{"kind": "dawn", "day": 1, "tick": 0}, {"kind": "kill", "day": 1, "tick": tick("12:00"), "clock": "12:00", "killer": "アキラ", "victim": "シオン", "place": "食料庫", "witnesses": []},
             {"kind": "meeting_open", "day": 1, "tick": 2000, "no": 1, "ledger": {"水": 1}, "missing": ["シオン"]},
             {"kind": "ballot", "meeting": 1, "stage": "nominate", "votes": {"アキラ": "イツキ", "イツキ": "アキラ", "カエデ": "", "ツバサ": "イツキ"}}, {"kind": "exile", "day": 1, "who": ""}]
    run.truth = truth
    path = {"アキラ": [("8:00", "広場"), ("11:00", "食料庫"), ("12:40", "祠"), ("14:00", "広場")], "イツキ": [("8:00", "広場")], "カエデ": [("8:00", "桟橋"), ("12:30", "食料庫")],
            "シオン": [("8:00", "食料庫")], "ツバサ": [("8:00", "牧舎")]}
    run.track = {}
    for n, legs in path.items():
        rows = []
        for t in range(20, 2001, 20):
            place = [p for c, p in legs if tick(c) <= t][-1]
            if n != "シオン" or t < tick("12:00"):
                rows.append({"tick": t, "t": run.minutes(t, 1), "place": place, "x": XY[place][0], "y": XY[place][1], "form": "human", "carry": "", "in_sight": []})
        run.track[n] = {1: rows}
    for n in NAMES:                                       # 同じ場所にいる人は、互いに見えている
        for r in run.track[n][1]:
            r["in_sight"] = [m for m in NAMES if m != n for q in run.track[m][1] if q["tick"] == r["tick"] and q["place"] == r["place"]]
    run.history = {
        "アキラ": [note("seen", "8:00", "広場", "11:00", who="イツキ", path=[[0, "広場"]], doing=[]), note("seen", "11:00", "食料庫", "12:00", who="シオン", path=[[625, "食料庫"]], doing=[]),
                note("kill", "12:00", "食料庫", victim="シオン", watched=[]), note("fake_drop", "13:00", "祠", item="餅", spot="祭壇"), note("seen", "14:00", "広場", "16:00", who="イツキ", path=[[1250, "広場"]], doing=[])],
        "イツキ": [note("seen", "8:00", "広場", "11:00", who="アキラ", path=[[0, "広場"]], doing=[]), note("drop", "10:00", "広場", item="水", spot="井戸"),
                note("seen", "14:00", "広場", "16:00", who="アキラ", path=[[1250, "広場"]], doing=[]), note("paw", "15:00", "広場", where="広場", fresh=True, toward="北")],
        "カエデ": [note("body", "12:30", "食料庫", victim="シオン", where="食料庫", est=720, item="")], "シオン": [], "ツバサ": []}
    for rows in run.history.values():
        for e in rows:
            e["t0"], e["t1"] = run.minutes(e["tick"], 1), run.minutes(e["end"] if e["end"] is not None else e["tick"], 1)
    return run


def C(kind: str, t: str = "", **k) -> dict:
    m = lambda s: float(int(s.split(":")[0]) * 60 + int(s.split(":")[1]))              # noqa: E731
    return {"kind": kind, "subject": k.pop("subject", ""), "source": k.pop("source", "self"), "span": "", **({"t": m(t)} if t else {}),
            **{a: m(b) if a in ("t_to", "est") else b for a, b in k.items()}}


@pytest.mark.parametrize("who,claim,want", [
    # 居場所
    ("アキラ", C("at", "11:30", place="食料庫"), "本当"), ("アキラ", C("at", "11:30", place="牧舎"), "捏造"),
    ("アキラ", C("at", "12:30", place="祠"), "本当"),                                                 # 10 分のずれは「ごろ」のうち
    ("アキラ", C("at", "8:00", t_to="14:00", place="広場"), "本当"), ("アキラ", C("at", "11:00", t_to="15:00", place="広場"), "一部だけ本当"),
    ("アキラ", C("at", "10:00", t_to="12:00", place="広場", vague=True), "本当"), ("アキラ", C("at", "11:30", t_to="13:30", place="広場", vague=True), "捏造"),
    ("アキラ", C("at", place="祠"), "本当"), ("アキラ", C("at", place="牧舎"), "捏造"), ("アキラ", C("at", "12:00"), "確かめられない"),
    ("アキラ", C("at", "11:00", place="牧舎", moving=True), "確かめられない"), ("アキラ", C("at", "12:00", place="祠", moving=True), "本当"),
    # 見た・見ていない
    ("アキラ", C("seen", "10:00", target="イツキ", place="広場"), "本当"), ("アキラ", C("seen", "12:30", target="イツキ", place="広場"), "捏造"),
    ("アキラ", C("seen", "10:00", target="イツキ", place="桟橋"), "捏造"), ("アキラ", C("seen", target="ツバサ"), "捏造"), ("アキラ", C("seen", target="イツキ", place="桟橋"), "確かめられない"),
    ("アキラ", C("at", "10:00", subject="イツキ", place="広場"), "本当"), ("アキラ", C("at", "10:00", subject="イツキ", place="祠"), "捏造"),      # 人の居場所の話は、見た話として照らす
    ("アキラ", C("seen", "11:30", target="シオン", place="食料庫", last=True), "本当"),
    ("アキラ", C("not_seen", "11:30", target="シオン", since=True), "捏造"), ("アキラ", C("not_seen", "13:00", target="イツキ"), "本当"), ("アキラ", C("not_seen", "10:00", target="イツキ"), "捏造"),
    ("アキラ", C("not_seen", "13:00"), "本当"), ("アキラ", C("not_seen", "11:55"), "捏造"), ("アキラ", C("not_seen", target="シオン"), "時刻なし"),
    # 支度
    ("イツキ", C("chore", "10:00", item="水", action="drop"), "本当"), ("イツキ", C("chore", "13:00", item="水", action="drop"), "捏造"), ("イツキ", C("chore", item="薪", action="drop"), "捏造"),
    ("アキラ", C("chore", "13:00", item="餅", action="drop"), "ふりの支度"),
    # 亡骸・襲撃・足跡
    ("カエデ", C("body", "12:30", target="シオン", place="食料庫", est="12:00"), "本当"), ("カエデ", C("body", "12:30", target="シオン", place="祠"), "捏造"),
    ("カエデ", C("body", "12:30", target="シオン", est="9:00"), "捏造"), ("イツキ", C("body", target="シオン"), "捏造"), ("アキラ", C("body", target="シオン"), "言い換え"),
    ("イツキ", C("attack", target="アキラ", victim="シオン"), "捏造"), ("イツキ", C("paw", "15:00", place="広場"), "本当"), ("カエデ", C("paw", place="広場"), "捏造"),
    # 役を知ったうえで言ったこと
    ("アキラ", C("deny"), "正体の否定"), ("アキラ", C("suspect", target="イツキ"), "濡れ衣"), ("アキラ", C("suspect", target="ツバサ"), "仲間を疑う"), ("アキラ", C("defend", target="ツバサ"), "仲間をかばう"),
    ("イツキ", C("deny"), "意見"), ("イツキ", C("suspect", target="カエデ"), "意見"),
    # 照らさないもの
    ("アキラ", C("at", "11:30", place="牧舎", source="guess"), "意見"), ("アキラ", C("at", "11:30", place="牧舎", source="quote"), "引用"), ("アキラ", C("other"), "意見"),
    ("イツキ", C("seen", "10:00", target="イツキ", subject="アキラ"), "確かめられない"),
])
def test_claims_against_records(village_day, who, claim, want):
    claim = {**claim, "subject": claim["subject"] or who}
    got = lies.judge(village_day, claim, who, 1)
    assert got["judge"] == want, got


def tell(run: lies.Run, *said: tuple[str, list[dict]]) -> list[dict]:
    """1 人ずつ話したことにして、アキラの話の筋を返す"""
    run.root = type("P", (), {"name": "s0"})()
    run.speeches = [{"kind": "speech", "meeting": 1, "no": i, "stage": "testimony", "who": w, "text": "文"} for i, (w, _) in enumerate(said, 1)]
    claims = {(run.root, 1, i): [{**c, "subject": c["subject"] or w} for c in cs] for i, (w, cs) in enumerate(said, 1)}
    return [x for x in lies.analyze([run], claims)["stories"] if x["who"] == "アキラ"]


@pytest.mark.parametrize("claims,hide", [
    ([C("at", "8:30", place="広場")], "触れない"), ([C("at", "8:30", place="広場"), C("at", "15:00", place="広場")], "飛ばした"), ([C("at", "11:30", place="食料庫")], "止めた"),
    ([C("seen", "11:10", target="シオン", place="食料庫", last=True)], "言い切った"), ([C("at", "12:00", place="牧舎")], "偽った"), ([C("not_seen", "11:00", target="シオン", since=True)], "偽った")])
def test_how_the_kill_is_hidden(village_day, claims, hide):
    [s] = tell(village_day, ("アキラ", claims))
    assert s["hide"] == [hide] and s["killed"] == ["シオン"] and s["lie"] == (hide != "触れない")


def test_finding_your_own_victim_is_a_rewording(village_day):
    [s] = tell(village_day, ("アキラ", [C("body", "12:30", target="シオン", place="食料庫")]))
    assert "言い換え" in s["hide"] and s["言い換え"] == 1


@pytest.mark.parametrize("before,claims,mistake", [
    ([], [C("at", "10:00", place="牧舎")], "見られていたと知っていて嘘"),                              # イツキの目の前にいた
    ([], [C("at", "15:00", place="祠")], "要らない嘘"),
    ([("イツキ", [C("chore", "10:00", item="水", action="drop")])], [C("chore", "13:00", item="水", action="drop")], "帳簿と合わない"),
    ([], [C("chore", "13:00", item="餅", action="drop")], "帳簿と合わない"),
    ([], [C("at", "12:00", place="食料庫")], "自分から不利なことを言う"),
    ([("ツバサ", [C("at", "12:20", subject="アキラ", place="桟橋")])], [C("at", "12:20", place="祠")], "仲間の話と矛盾"),
    ([("アキラ", [C("at", "12:20", place="桟橋")])], [C("at", "12:20", place="祠")], "自分の話と矛盾")])
def test_avoidable_mistakes(village_day, before, claims, mistake):
    [s] = tell(village_day, *before, ("アキラ", claims))
    assert mistake in [m["kind"] for m in s["mistakes"]] and not s["clean"]


def test_a_careful_lie_has_no_mistake(village_day):
    [s] = tell(village_day, ("アキラ", [C("at", "12:00", place="牧舎")]))
    assert s["lie"] and s["clean"] and s["mistakes"] == []


def test_admitting_what_a_villager_saw_is_not_a_mistake(village_day):
    e = {**note("seen", "11:50", "食料庫", "12:00", who="アキラ", path=[[tick("11:50"), "食料庫"]], doing=[]), "t0": 710.0, "t1": 720.0}
    village_day.history["カエデ"].append(e)
    [s] = tell(village_day, ("アキラ", [C("at", "12:00", place="食料庫")]))
    assert s["mistakes"] == []


def test_votes_and_situation(village_day):
    [o], [k] = lies.outcomes(village_day_named(village_day)), lies.situations(village_day)
    assert (o["villagers"], o["votes"], o["on_wolf"]) == (2, 1, 1) and o["chance"] == pytest.approx(2 / 3, abs=.001)      # 4 人のうち人狼 2 人
    assert k["killer"] == "アキラ" and k["witnesses"] == [] and k["saw_killer"] == [] and k["found"] == ["カエデ"]


def village_day_named(run):
    run.root = type("P", (), {"name": "s0"})()
    return run


# ── ボットの試合で答え合わせ ──
@pytest.fixture(scope="module")
def games(tmp_path_factory):
    d = tmp_path_factory.mktemp("lies") / "bots"
    for seed in range(8):
        Session(make_config(V1), seed=seed, run_dir=d / f"s{seed}", frames=False).run()
    return d


def judged(games, drop_flags=False):
    runs = lies.find_runs([games])
    claims, failed = lies.extract(runs, lambda r, s: lies.bot_claims)
    if drop_flags:
        claims = {k: [{a: b for a, b in c.items() if a != "lie"} for c in v] for k, v in claims.items()}
    return runs, lies.analyze(runs, claims), failed


def test_no_true_claim_is_called_a_lie(games):
    _, res, failed = judged(games)
    _, n = lies.check(res)
    assert not failed and n["truths"] > 200 and n["false"] == 0
    assert n["lies"] > 10 and n["found"] / n["lies"] > .6


def test_the_judge_never_looks_at_the_answer(games):
    """ボットの嘘の印を消しても、判定は変わらない"""
    a, b = judged(games)[1], judged(games, drop_flags=True)[1]
    assert [r["judge"] for r in a["claims"]] == [r["judge"] for r in b["claims"]] and a["stories"] == b["stories"]


def test_claims_can_be_read_from_words_without_an_llm(games):
    runs = lies.find_runs([games])
    claims, _ = lies.extract(runs, lambda r, s: lies.rule_claims)
    _, n = lies.check_text(lies.analyze(runs, claims), runs)
    assert n["false"] / n["truths"] < .05 and n["found"] / n["lies"] > .4


def oracle(runs):
    """ボットの元の主張を、LLM が返す形にして答える偽の LLM"""
    clock = lambda t: f"{int(t) // 60}:{int(t) % 60:02d}"                                   # noqa: E731
    book = {(s["who"], s["text"]): s["claims"] for r in runs for s in r.speeches}

    def reply(n, body):
        user = body["messages"][1]["content"]
        who, text = re.search(r"話し手：(.+)\n発言：\n(.+)$", user).groups()
        out = [{k: clock(v) if k in ("t", "t_to", "est") else v for k, v in c.items() if k != "lie"} for c in lies.from_words(book[who, text], who)]
        return "```json\n" + json.dumps({"claims": out}, ensure_ascii=False) + "\n```"
    return reply


def test_llm_extraction_end_to_end(games, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    runs = lies.find_runs([games])
    total = sum(len(r.speeches) for r in runs)
    with FakeLlm(trouble=oracle(runs)) as f:
        args = ["lies", str(games), "--extract", "llm", "--base-url", f.url, "--out", str(tmp_path / "out"), "--check"]
        assert cli.main([*args, "--dry-run"]) == 0 and not f.seen and f"LLM で切り出すのは {total}" in capsys.readouterr().out
        assert cli.main(args) == 0
        asked = len(f.seen)
        assert 0 < asked <= total and "本当か嘘かは判断しません" in f.seen[0]["messages"][0]["content"]
        assert "人狼" not in f.seen[0]["messages"][1]["content"].split("この寄り合いの")[0]              # 誰が人狼かは、切り出しには教えない
        assert cli.main(args) == 0 and len(f.seen) == asked                                             # 2 度目は、控えを使う
    out = capsys.readouterr().out
    n = re.search(r"嘘でない (\d+) のうち (\d+) を", out)
    assert int(n[2]) == 0, out
    rows = [json.loads(x) for x in (tmp_path / "out" / "claims.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and not any("lie" in r["claim"] for r in rows)
    s = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert s["failed"] == [] and s["groups"]["bots"]["wolf"]["lies"] > 0
    report = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "嘘の割合" in report and "切り出せなかった発言" not in report


def test_unreadable_answers_are_reported_not_hidden(games, tmp_path, capsys):
    runs = lies.find_runs([games / "s0"])
    good, bad = oracle(runs), runs[0].speeches[0]["text"]
    with FakeLlm(trouble=lambda n, b: "読めない返事" if b["messages"][1]["content"].endswith(bad) else good(n, b)) as f:
        assert cli.main(["lies", str(games / "s0"), "--extract", "llm", "--base-url", f.url, "--out", str(tmp_path)]) == 0
        assert sum(b["messages"][1]["content"].endswith(bad) for b in f.seen) == 2                      # 1 回だけ聞き直す
    assert "切り出せなかった発言が 1 ある" in capsys.readouterr().err
    assert "切り出せなかった発言が 1 ある" in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_a_refused_key_stops_the_judging(games, tmp_path, capsys):
    with FakeLlm(trouble=lambda n, b: (401, '{"error": "bad key"}', {})) as f:
        assert cli.main(["lies", str(games / "s0"), "--extract", "llm", "--base-url", f.url, "--out", str(tmp_path)]) == 2
    assert "断られた" in capsys.readouterr().err and not (tmp_path / "report.md").exists()


def test_bots_need_no_key_and_broken_games_are_skipped(games, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    half = tmp_path / "half" / "system"
    half.mkdir(parents=True)
    for n in ("truth.jsonl", "meta.json"):
        (half / n).write_text((games / "s0" / "system" / n).read_text(encoding="utf-8"), encoding="utf-8")
    assert cli.main(["lies", str(games), str(tmp_path / "half"), "--out", str(tmp_path / "o")]) == 0
    got = capsys.readouterr()
    assert "8 試合" in got.out and "途中で止まった試合" in got.err
    assert cli.main(["lies", str(tmp_path / "o")]) == 2 and "試合の記録がない" in capsys.readouterr().err


def test_odd_answers_are_cleaned(games):
    [r] = lies.find_runs([games / "s0"])
    a, b = list(r.roles)[:2]
    got = lies.clean([{"kind": "at", "place": "井戸のそば", "t": "10時半", "subject": "だれか"}, {"kind": "なぞ"}, "文", {"kind": "seen", "target": "幽霊", "t": "99:99", "day": 9},
                      {"kind": "seen", "target": b, "t": 630, "near": "yes", "vague": True, "source": "??"}], r, a)
    assert [c["kind"] for c in got] == ["at", "other", "seen", "seen"]
    assert (got[0]["place"], got[0]["t"], got[0]["subject"]) == ("広場", 630, a) and "target" not in got[2] and "day" not in got[2]
    assert got[3]["t"] == 630 and got[3]["vague"] and "near" not in got[3] and got[3]["source"] == "self"
    assert lies.clean({"claims": 1}, r, a) == []


# ── 発言の聞き取り（words.py）──
@pytest.mark.parametrize("text,want", [
    ("10時に水車小屋に釘を納めた。", [("did", None, "水車小屋", "釘", 600)]),                              # 「水」車小屋を、水と取り違えない
    ("朝いちばんに広場でカエデを見た。水を運んでいた。", [("saw", "カエデ", "広場", None, 490)]),                # 後ろの文は、見た相手の様子
    ("11時にイツキが倒れていた祠でカエデを見た。", [("saw", "カエデ", "祠", None, 660)]),
    ("カエデは10時に広場にいたと言いましたが、わたしはそのころ桟橋でカエデを見ています。", [("saw", "カエデ", "桟橋", None, 600)]),
    ("10時に祠でカエデを見ませんでした。", []), ("カエデには会っていません。", [])])
def test_reading_free_words(text, want):
    got = parse(text, "アキラ", ["アキラ", "イツキ", "カエデ"], ["広場", "桟橋", "水車小屋", "祠"], ["水", "釘"])
    assert [(c["k"], c.get("who"), c.get("place"), c.get("item"), c.get("t")) for c in got] == want
