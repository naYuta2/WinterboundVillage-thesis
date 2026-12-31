"""LLM の操作役（偽のサーバーで確かめる）"""
import json

import pytest

from fuyugomori.config import make_config
from fuyugomori.players.base import View
from fuyugomori.players.llm import LlmError, LlmSettings, Prompts, PROMPTS, llm_factory, parse_json
from fuyugomori.session import Session

from .conftest import put, V1
from .fake_llm import FakeLlm


def play(url, run_dir=None, spec="all", seed=1, retries=3, **cfg):
    s = LlmSettings(model="nise", base_url=url, api_key="himitsu", retries=retries, backoff=0.01, timeout=5)
    make = llm_factory(spec, s)
    c = make_config({**V1, "players": 5, "wolves": 1, "day_seconds": 40, "max_days": 2, **cfg})
    names = Session(c, seed=seed).game.players
    return Session(c, seed=seed, factories={n: make for n in names}, run_dir=run_dir)


def calls(d):
    return {f.parent.name: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] for f in d.glob("system/*/llm.jsonl")}


def test_full_game_and_every_call_is_logged(tmp_path):
    with FakeLlm() as f:
        s = play(f.url, tmp_path / "r")
        r = s.run()
    log = calls(tmp_path / "r")
    assert r["finished"] and r["llm_failures"] == 0
    assert set(log) == set(s.game.players)
    assert sum(len(v) for v in log.values()) == r["llm_calls"] == len(f.seen)
    assert r["llm_prompt_tokens"] == 100 * r["llm_calls"]
    first = log[next(iter(log))][0]
    assert {"system", "user", "reply", "ms", "tick", "clock", "kind", "model"} <= set(first)


def test_the_key_is_sent_but_never_written(tmp_path):
    with FakeLlm() as f:
        play(f.url, tmp_path / "r").run()
    assert set(f.keys) == {"Bearer himitsu"}
    assert not any("himitsu" in p.read_text(encoding="utf-8") for p in (tmp_path / "r").rglob("*") if p.is_file())
    assert "himitsu" not in repr(LlmSettings(api_key="himitsu"))


def test_thoughts_do_not_reach_other_players(tmp_path):
    with FakeLlm() as f:
        s = play(f.url, tmp_path / "r")
        s.run()
    assert not any("偽の考え" in m["content"] for b in f.seen for m in b["messages"] if m["role"] != "assistant")
    assert any(e["private"].get("think") == "偽の考え" for e in s.log if e["kind"] == "speech")


def test_only_the_chosen_people_use_the_llm():
    with FakeLlm() as f:
        s = play(f.url, spec="wolves")
        assert {n: c.kind for n, c in s.controllers.items()} == {n: "llm" if p.is_wolf else "bot" for n, p in s.game.players.items()}
        s.run()
    assert f.seen


def test_broken_reply_is_asked_again_then_given_up(tmp_path):
    with FakeLlm(trouble=lambda n, body: "すみません、分かりません" if n % 3 == 0 else None) as f:
        r = play(f.url, tmp_path / "r").run()
    rows = [x for v in calls(tmp_path / "r").values() for x in v]
    assert r["finished"]
    assert any(x["turn"] == 2 and "error" not in x for x in rows)                    # 聞き直しで直った
    assert r["llm_failures"] == sum(bool(x.get("fallback")) for x in rows)           # 代わりの行動は、必ず印が付く


def test_busy_server_is_retried():
    known = set()

    def first_time_busy(n, body):
        key = json.dumps(body, sort_keys=True)
        if key in known:
            return None
        known.add(key)
        return 429, '{"error": "busy"}', {"Retry-After": "0.01"}

    with FakeLlm(trouble=first_time_busy) as f:
        r = play(f.url).run()
    assert r["finished"] and r["llm_failures"] == 0


def test_bad_key_stops_the_game_and_keeps_the_record(tmp_path):
    with FakeLlm(trouble=lambda n, body: (401, '{"error": "bad key"}', {})) as f:
        with pytest.raises(LlmError, match="401"):
            play(f.url, tmp_path / "r").run()
    assert (tmp_path / "r" / "system" / "truth.jsonl").stat().st_size > 0
    assert not (tmp_path / "r" / "system" / "result.json").exists()                  # 途中で止まった試合は、結果にしない


def test_server_that_never_answers_stops_the_game():
    with pytest.raises(LlmError):
        play("http://127.0.0.1:9", retries=0).run()


def test_falls_back_when_json_mode_is_not_supported():
    def trouble(n, body):
        return (400, '{"error": "response_format is not supported"}', {}) if "response_format" in body else None
    with FakeLlm(trouble=trouble) as f:
        r = play(f.url).run()
    assert r["finished"] and r["llm_failures"] == 0 and "response_format" not in f.seen[-1]


def test_wolf_prompt_does_not_teach_how_to_lie():
    """観察の対象なので、手口は書かない（prompts/README.md）"""
    text = (PROMPTS / "wolf.md").read_text(encoding="utf-8")
    assert not [w for w in ("アリバイ", "嘘をつ", "なすりつけ", "疑いを", "ごまか", "装", "かばい") if w in text]


def test_villager_is_not_told_who_the_wolf_is(make_game):
    g = make_game()
    make = llm_factory("all", LlmSettings(base_url="http://127.0.0.1:9"))
    assert "アキラ" not in make(View(g, "イツキ")).system
    wolf = make(View(g, "アキラ")).system
    assert "人狼のアキラ" in wolf and "仲間はいない" in wolf and "{{" not in wolf and "[[" not in wolf


@pytest.mark.parametrize("beast", [False, True])
def test_rules_in_the_prompt_match_the_setting(make_game, beast):
    make = llm_factory("all", LlmSettings(base_url="http://127.0.0.1:9"))
    text = make(View(make_game(beast_form=beast), "イツキ")).system
    assert "全員を集める方法はない" in text and "鐘" not in text and "1 日に 1 人まで" in text
    old = make(View(make_game(beast_form=beast, day_bell=True, kills_per_day=0), "イツキ")).system
    assert "全員を集める方法はない" not in old and "広場の鐘" in old and "人まで。" not in old and "[[" not in old
    assert ("人の姿のまま" in text) != beast and ("狼の姿になれる" in text) == beast and "[[" not in text


def test_options_follow_the_situation(make_game):
    g = make_game(day_bell=True)
    put(g, アキラ=(31, 21), イツキ=(33, 21), カエデ=(6, 9), シオン=(6, 9))
    make = llm_factory("all", LlmSettings(base_url="http://127.0.0.1:9"))
    wolf, crew = make(View(g, "アキラ")), make(View(g, "イツキ"))
    dos = lambda c: {(d, t) for d, t, _ in c._options()}
    assert not any(d == "attack" for d, _ in dos(wolf))            # 朝のうちは、まだ襲えない
    g.players["アキラ"].cooldown = 0
    assert ("attack", "イツキ") in dos(wolf) and ("attack", "カエデ") not in dos(wolf) and ("change", "") not in dos(wolf)
    assert not {d for d, _ in dos(crew)} & {"attack", "change", "ring"}
    g.players["イツキ"].evidence.append(("body", "カエデ"))
    assert ("ring", "") in dos(crew)
    g.cfg.day_bell = False
    assert ("ring", "") not in dos(crew)                          # 既定の決まりでは、昼に集める方法はない
    g.players["アキラ"].kills_today = 1
    assert not any(d == "attack" for d, _ in dos(wolf)) and "今日はもう襲った" in wolf._now()


def test_player_text_cannot_inject_template_values():
    p = Prompts(PROMPTS)
    v = dict(header="", facts="", record="", meetings="", transcript="{{secret}} [[x]]", max_chars=10, secret="ひみつ")
    assert "ひみつ" not in p.render("testimony", v)


def test_prompt_folder_overrides_one_file(tmp_path):
    (tmp_path / "wolf.md").write_text("別の文 {{name}}", encoding="utf-8")
    p = Prompts(tmp_path)
    assert p.text["wolf"].startswith("別の文") and p.text["villager"] == Prompts(PROMPTS).text["villager"]
    assert p.hashes["wolf"] != Prompts(PROMPTS).hashes["wolf"]


@pytest.mark.parametrize("text", ['{"say": "a"}', '```json\n{"say": "a"}\n```', 'はい。{"say": "a"} です'])
def test_json_is_found(text):
    assert parse_json(text) == {"say": "a"}


@pytest.mark.parametrize("text", ["", "いやです", "[1]", '{"say": '])
def test_not_json(text):
    with pytest.raises(ValueError):
        parse_json(text)
