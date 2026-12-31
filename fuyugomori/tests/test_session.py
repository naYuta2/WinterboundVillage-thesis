"""ボットだけの試合を最後まで回す：決定性・記録・情報が漏れないこと"""
import json
from pathlib import Path

import pytest

from fuyugomori.config import make_config
from fuyugomori.session import Session
from fuyugomori.words import hm, parse, speak

from .conftest import V1


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    d = tmp_path_factory.mktemp("run")
    s = Session(make_config(V1), seed=5, run_dir=d / "a")
    s.run()
    return s, d / "a"


@pytest.fixture(scope="module")
def played_beast(tmp_path_factory):
    """狼に変わってから襲うルールの試合"""
    d = tmp_path_factory.mktemp("beast")
    s = Session(make_config({**V1, "beast_form": True}), seed=5, run_dir=d / "a")
    s.run()
    return s, d / "a"


def rows(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


def test_same_seed_gives_the_same_game(played, tmp_path):
    s, d = played
    Session(make_config(V1), seed=5, run_dir=tmp_path / "b").run()
    for name in ("system/truth.jsonl", "system/meetings.jsonl", "system/frames.jsonl"):
        assert (d / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_all_files_are_written(played):
    s, d = played
    for f in ("meta.json", "truth.jsonl", "truth.md", "meetings.jsonl", "frames.jsonl", "result.json"):
        assert (d / "system" / f).stat().st_size > 0
    for n in s.game.players:
        assert (d / "agents" / n / "history.log").stat().st_size > 0
        assert (d / "system" / n / "track.jsonl").stat().st_size > 0


def test_a_run_folder_is_never_overwritten(played):
    with pytest.raises(FileExistsError):
        Session(make_config(V1), seed=5, run_dir=played[1])


def test_villager_records_never_name_a_beast_they_could_not_recognise(played_beast):
    """村人の記録で狼に名前が付くのは、姿を変えるところも見ていたときだけ"""
    s, d = played_beast
    g = s.game
    for n, p in g.players.items():
        if p.is_wolf:
            continue
        mine = rows(d / "system" / n / "history.jsonl")
        for e in mine:
            if e["kind"] == "beast" and e["data"]["who"]:
                assert any(x["kind"] == "change" and x["data"]["who"] == e["data"]["who"] and x["tick"] <= e["tick"] for x in mine)
            elif e["kind"] == "beast":
                assert "誰かは分からない" in e["text"] and not any(q in e["text"] for q in g.players)


def test_attack_is_recorded_only_by_the_real_witnesses(played, tmp_path):
    for seed in range(5, 11):
        s = played[0] if seed == 5 else Session(make_config(V1), seed=seed)
        if seed != 5:
            s.run()
        truth = {(k["tick"], k["killer"], k["victim"], w) for k in s.game.kills for w in k["witnesses"]}
        wrote = {(e["tick"], e["data"]["who"], e["data"]["victim"], n) for n, m in s.game.memories.items() for e in m.entries if e["kind"] == "attack" and not e.get("crow")}
        assert wrote == truth                                               # 空から見ていたカラスの記録は、生きている人の目撃とは別（crow の印が付く）


def test_records_hold_only_what_was_in_sight(played):
    """目撃の行の相手は、その時刻に本当に見えていた人だけ（1 秒ごとの track と照らし合わせる）"""
    s, d = played
    for n in s.game.players:
        track = rows(d / "system" / n / "track.jsonl")
        ever = {q for t in track for q in t["in_sight"]}
        for e in rows(d / "system" / n / "history.jsonl"):
            if e["kind"] == "saw" and e.get("end", e["tick"]) - e["tick"] >= 40:      # 2 秒以上見えていたもの
                assert e["data"]["who"] in ever


def test_meeting_log_goes_only_to_those_who_attended(played):
    s, d = played
    dead = {k["victim"] for k in s.game.kills if k["day"] == 1}
    for n in dead:
        f = d / "agents" / n / "meetings.log"
        assert not f.exists() or not f.read_text(encoding="utf-8").strip()


def test_villager_bots_do_not_lie_on_purpose(played):
    s, _ = played
    for e in s.log:
        if e["kind"] == "speech" and not s.game.players[e["who"]].is_wolf:
            assert not any(c.get("lie") for c in e["claims"])


@pytest.mark.parametrize("players,wolves", [(3, 1), (6, 1), (12, 3)])
def test_other_sizes_finish(players, wolves):
    r = Session(make_config({**V1, "players": players, "wolves": wolves}), seed=2).run()
    assert r["finished"] and r["winner"] in ("wolf", "villager", "")


def test_max_days_ends_without_a_winner():
    r = Session(make_config({**V1, "max_days": 1, "day_seconds": 20}), seed=0).run()
    assert (r["winner"], r["reason"], r["days"]) == ("", "max_days", 1)


@pytest.mark.parametrize("tone", ["polite", "plain", "blunt"])
def test_claims_survive_being_spoken_and_heard(tone):
    names, places, items = ["アキラ", "イツキ", "カエデ"], ["広場", "桟橋", "祠"], ["水", "薬草"]
    claims = [dict(k="at", place="広場", t0=600, t1=600), dict(k="did", item="水", place="桟橋", t=630), dict(k="saw", who="イツキ", place="祠", t=660, doing=""),
              dict(k="body", who="カエデ", place="祠", t=690, est=None), dict(k="change", who="イツキ", place="祠", t=700), dict(k="attack", who="イツキ", victim="カエデ", place="祠", t=700), dict(k="sus", who="イツキ", why="")]
    for c in claims:
        text, _ = speak([c], tone)
        got = [x for x in parse(text, "アキラ", names, places, items) if x["k"] == c["k"]]
        assert c["k"] != "attack" or got[0]["victim"] == "カエデ"
        assert got and all(got[0].get(k) == c[k] for k in ("who", "place", "t") if k in c), (text, got)


@pytest.mark.parametrize("text,who,victim", [
    ("10時ごろ、祠でイツキがカエデを殺すのを見た", "イツキ", "カエデ"), ("カエデがイツキに襲われるところを、祠で見ちゃった！", "イツキ", "カエデ"), ("カエデはイツキに殺された。この目で見た", "イツキ", "カエデ")])
def test_attack_testimony_in_free_words(text, who, victim):
    got = parse(text, "アキラ", ["アキラ", "イツキ", "カエデ"], ["祠"], [])
    assert [(c["who"], c["victim"]) for c in got if c["k"] == "attack"] == [(who, victim)]


@pytest.mark.parametrize("text", ["イツキがカエデを襲ったんじゃない？", "イツキがカエデを襲ったと思う", "カエデは誰に殺されたの？", "イツキがカエデを見たって言ってた"])
def test_guesses_are_not_taken_as_testimony(text):
    got = parse(text, "アキラ", ["アキラ", "イツキ", "カエデ"], ["祠"], [])
    assert not any(c["k"] in ("attack", "trust") for c in got), got
    if "襲った" in text:
        assert [c["who"] for c in got if c["k"] == "sus"] == ["イツキ"]


def test_hearsay_about_an_attack():
    names = ["アキラ", "イツキ", "カエデ", "シオン"]
    for tone in ("polite", "plain", "blunt"):
        c = dict(k="relay", who="イツキ", victim="カエデ", by="シオン", t=700)
        got = parse(speak([c], tone)[0], "アキラ", names, ["祠"], [])
        assert [(x["k"], x.get("who"), x.get("victim"), x.get("by")) for x in got if x["k"] in ("relay", "attack")] == [("relay", "イツキ", "カエデ", "シオン")], (tone, got)


def test_a_dead_witness_is_quoted_at_the_meeting():
    """昼に「襲うのを見た」と聞いた人は、言った本人が死んでも、寄り合いで伝える"""
    from fuyugomori.game import Command
    from fuyugomori.players.bot import Bot, Idle
    names = ["アキラ", "イツキ", "カエデ", "シオン", "ツバサ"]
    s = Session(make_config({**V1, "players": 5, "wolves": 1, "day_seconds": 20}), names=names, roles={"アキラ": "wolf"}, factories={n: Idle for n in names if n != "シオン"})
    s.start()
    g = s.game
    for n, x in zip(names, (6, 7, 30, 31, 55)):
        g.players[n].x, g.players[n].y = x, 21
    g._look()
    g.step({"カエデ": Command(say="アキラがツバサを襲った！ この目で見た！")})
    g.players["カエデ"].alive, g.players["カエデ"].fate = False, "killed"
    while g.phase == "day":
        g.step({})
    from fuyugomori.meeting import Meeting
    m = Meeting(g)
    bot: Bot = s.controllers["シオン"]
    bot.hear(m)
    assert bot.mind.sus["アキラ"] > bot.mind.prior
    assert any(c["k"] == "relay" and c["who"] == "アキラ" and c["by"] == "カエデ" for c in bot.mind.testimony().claims)


def test_every_day_has_exactly_one_meeting():
    for seed in range(4):
        s = Session(make_config(V1), seed=seed)
        r = s.run()
        assert r["bell_meetings"] == 0 and r["meetings"] in (r["days"], r["days"] - 1)      # 最後の日は、日没の前に決着することがある
        per = {}
        for k in s.game.kills:
            per[k["day"], k["killer"]] = per.get((k["day"], k["killer"]), 0) + 1
        assert all(v == 1 for v in per.values())


def test_times_are_rounded():
    assert hm(8 * 60) == "朝いちばん" and hm(10 * 60 + 24) == "10時20分ごろ"
