"""部屋とサーバー：待合・席・復帰・見せてよいものだけを送ること"""
import asyncio
import json
import urllib.error
import urllib.request

import pytest

from fuyugomori import room as room_mod, session as session_mod
from fuyugomori.config import make_config
from fuyugomori.room import Room
from fuyugomori.server import Server

from .conftest import V1


class Clock:
    """手で進める時計"""
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def strftime(self, *_):
        return "20260101_000000"


class Table:
    """部屋と、つないだ人たち"""
    def __init__(self, clock, **cfg):
        self.clock = clock
        self.room = Room(make_config({**V1, "players": 5, "wolves": 1, "day_seconds": 30, **cfg}), seed=3)
        self.got = {}

    def join(self, **prefs) -> int:
        cid = self.room.connect()
        self.got[cid] = []
        self.room.receive(cid, {"t": "hello"})
        if prefs:
            self.room.receive(cid, {"t": "prefs", **prefs})
        self.flush()
        return cid

    def send(self, cid, t, **m):
        self.room.receive(cid, {"t": t, **m})
        self.flush()

    def flush(self):
        for cid, m in self.room.out:
            self.got.setdefault(cid, []).append(json.loads(json.dumps(m, ensure_ascii=False)))
        self.room.out = []

    def run(self, seconds):
        for _ in range(round(seconds * 20)):
            self.clock.t += .05
            self.room.tick()
            self.flush()

    def last(self, cid, t):
        return next((m for m in reversed(self.got[cid]) if m["t"] == t), None)


@pytest.fixture
def table(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(room_mod, "time", clock)
    monkeypatch.setattr(session_mod, "time", clock)
    return lambda **cfg: Table(clock, **cfg)


def test_role_and_name_wishes_are_kept(table):
    t = table()
    a, b = t.join(name="アキラ", role="wolf"), t.join(name="イツキ")
    t.send(a, "start")
    ga, gb = t.last(a, "game"), t.last(b, "game")
    assert (ga["seat"], ga["role"], ga["sight"]) == ("アキラ", "wolf", 8)
    assert (gb["seat"], gb["role"], gb["sight"]) == ("イツキ", "villager", 5)
    assert "roles" not in ga and "roles" not in gb and "mates" in ga


def test_two_people_cannot_take_the_same_name_and_wishes_stay_private(table):
    t = table()
    a, b = t.join(name="アキラ", role="wolf"), t.join(name="アキラ")
    assert t.last(b, "error") and t.last(b, "lobby")["me"]["name"] == ""
    assert all("role" not in p for p in t.last(b, "lobby")["people"])


def test_only_the_host_starts_and_bad_settings_are_refused(table):
    t = table()
    a, b = t.join(), t.join()
    t.send(b, "start")
    assert t.room.phase == "lobby"
    t.send(b, "options", options={"wolves": 2})
    assert t.last(a, "lobby")["options"]["wolves"] == 1
    t.send(a, "options", options={"wolves": 4})
    assert t.last(a, "error") and t.last(a, "lobby")["options"]["wolves"] == 1
    t.send(a, "options", options={"wolves": 2, "sight_wolf": 99})
    assert t.last(a, "lobby")["options"]["wolves"] == 2 and t.room.base.sight_wolf == 8


def test_player_is_sent_only_what_they_can_see(table):
    t = table()
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(25)
    g = t.room.session.game
    assert t.last(a, "snap") and not t.last(a, "frame") and not t.last(a, "roles")
    for m in t.got[a]:
        if m["t"] == "snap":
            me = m["me"]
            for q in m["p"]:
                assert (q[1] - me["x"]) ** 2 + (q[2] - me["y"]) ** 2 <= (5 + .31) ** 2 + 1e-6 and g.village.can_see(me["x"], me["y"], q[1], q[2], 5.35)
            assert all(w[4] == "" for w in m["w"])                      # 狼の姿の名前は、村人には送らない
    wolf = next(n for n, p in g.players.items() if p.is_wolf)
    assert not any('"wolf"' in json.dumps(m) for m in t.got[a] if m["t"] in ("snap", "game", "notes", "chores", "meeting")), wolf


def test_input_moves_only_my_own_seat(table):
    t = table(day_seconds=60)
    a, b = t.join(name="アキラ", role="villager"), t.join(name="イツキ", role="villager")
    t.send(a, "start")
    t.run(9.1)
    g = t.room.session.game
    x0, y0, x1 = g.players["アキラ"].x, g.players["アキラ"].y, g.players["イツキ"].x
    t.send(a, "input", mx=0, my=1)
    t.run(.5)
    assert (g.players["アキラ"].x, g.players["アキラ"].y) != (x0, y0) and g.players["イツキ"].x == x1
    assert g.players["アキラ"].moving and not g.players["イツキ"].moving
    t.send(a, "input", mx="なぞ", my=None)                                  # おかしな値は無視する
    t.send(a, "input", mx=1e9, my=float("inf"))
    t.run(.5)


def test_player_stops_where_the_screen_stopped(table):
    """歩くのは 0.05 秒きざみなので、止まる位置に端数が出る。画面で止まった所まで、普段の速さで詰める"""
    t = table(day_seconds=60)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(9.1)
    g = t.room.session.game
    p = g.players["アキラ"]
    p.x, p.y = 31.0, 21.0
    t.send(a, "input", mx=1, my=0)
    t.run(.5)
    x, angle = p.x, p.angle
    t.send(a, "input", mx=0, my=0, x=x - .08, y=21.0)                    # 行きすぎていた：向きは変えずに戻る
    t.run(.05)
    assert abs(p.x - (x - .08)) < .01 and p.angle == angle and not p.moving
    t.send(a, "input", mx=0, my=0, x=p.x + .3, y=21.0)
    was = p.x
    t.run(.05)
    assert 0 < p.x - was <= g.cfg.speed / 20 + 1e-9                      # 1 tick に進むのは、普段の速さまで
    t.run(.5)
    was = p.x
    for bad in (dict(x=p.x + 5, y=21.0), dict(x="なぞ", y=None), dict(x=float("nan"), y=1), dict(x=1)):
        t.send(a, "input", mx=0, my=0, **bad)                            # 遠い位置や、おかしな値では動かない
        t.run(.3)
        assert p.x == was


def test_speaking_and_voting_reach_the_meeting(table):
    t = table(day_seconds=20)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    said = voted = 0
    for _ in range(4000):
        t.run(.05)
        m = t.last(a, "meeting") if t.room.session.meeting else None
        mine = m and m["mine"]
        if mine and mine["id"] in t.room.session.meeting.__dict__.get("_seen", set()):
            continue
        if mine:
            t.room.session.meeting.__dict__.setdefault("_seen", set()).add(mine["id"])
            if mine["options"]:
                voted += 1
                t.send(a, "vote", target=mine["options"][0], ask=mine["id"])
            else:
                said += 1
                t.send(a, "speak", text=f"発言{said}", ask=mine["id"])
        if t.room.session.meetings and t.room.session.meeting is None:
            break
    lines = t.room.session.meetings[0].lines
    assert said and voted and any(x.who == "アキラ" and x.text == "発言1" for x in lines)
    assert t.room.session.meetings[0].ballots[0].votes["アキラ"] != ""
    assert t.last(a, "closing")


def test_silent_human_times_out(table):
    t = table(day_seconds=20, human_speak_seconds=5, human_vote_seconds=5, discussion_rounds=1)
    a = t.join(name="アキラ", role="villager")
    t.send(a, "start")
    t.run(9 + 20 + 240)
    assert t.room.session.meetings and t.room.session.game.day >= 2 or t.room.phase == "over"


def test_reload_returns_to_the_same_seat_and_long_absence_hands_over(table):
    t = table(day_seconds=600)
    a, b = t.join(name="アキラ", role="villager"), t.join(name="イツキ", role="villager")
    token = t.last(a, "static")["token"]
    t.send(a, "start")
    t.run(10)
    t.room.disconnect(a)
    t.run(30)
    c = t.room.connect()
    t.send(c, "hello", token=token)
    assert t.last(c, "game")["seat"] == "アキラ" and t.room.session.controllers["アキラ"].kind == "human"
    t.room.disconnect(c)
    t.run(91)
    assert t.room.session.controllers["アキラ"].kind == "bot"             # 戻らなければ、ボットが引き継ぐ
    assert any(e["kind"] == "takeover" for e in t.room.session.log + t.room.session.game.events)     # 記録にも残る


def test_token_of_someone_online_cannot_be_stolen(table):
    t = table()
    a = t.join(name="アキラ", role="wolf")
    token = t.last(a, "static")["token"]
    t.send(a, "start")
    c = t.room.connect()
    t.send(c, "hello", token=token)
    assert t.last(c, "game")["seat"] == "" and t.room.clients[a].seat == "アキラ"


def test_pause_stops_the_village_only_when_alone(table):
    t = table()
    a = t.join(role="villager")
    t.send(a, "start")
    t.run(10)
    t.send(a, "pause", on=True)
    k = t.room.session.game.tick
    t.run(3)
    assert t.room.session.game.tick == k
    t.send(a, "pause", on=False)
    t.run(1)
    assert t.room.session.game.tick > k
    t2 = table()
    a, b = t2.join(role="villager"), t2.join(role="villager")
    t2.send(a, "start")
    t2.send(a, "pause", on=True)
    assert not t2.room.paused


def test_watcher_sees_all_and_quitting_goes_home(table):
    t = table()
    w = t.join(watch=True)
    t.send(w, "start")
    t.run(3)
    assert t.last(w, "game")["watch"] and len(t.last(w, "game")["roles"]) == 5 and len(t.last(w, "frame")["p"]) == 5
    t.send(w, "quit")
    assert t.room.phase == "lobby" and t.last(w, "home")


def test_one_player_quitting_leaves_the_other_playing(table):
    t = table()
    a, b = t.join(name="アキラ"), t.join(name="イツキ")
    t.send(a, "start")
    t.send(a, "quit")
    assert t.room.phase == "game" and t.room.session.controllers["アキラ"].kind == "bot" and t.room.session.controllers["イツキ"].kind == "human"


def test_garbage_is_ignored(table):
    t = table()
    a = t.join()
    for m in (None, 3, [], {}, {"t": 5}, {"t": "__class__"}, {"t": "nai"}, {"t": "prefs", "name": 7}, {"t": "options", "options": 3}, {"t": "vote"}, {"t": "speak"}):
        t.room.receive(a, m)
    assert t.room.phase == "lobby"


def test_watching_to_the_end_gives_a_result(table):
    t = table(day_seconds=20, max_days=2)
    w = t.join(watch=True)
    t.send(w, "start")
    t.send(w, "speed", speed=8)
    for _ in range(300):
        t.run(1)
        if t.room.phase == "over":
            break
    r = t.last(w, "over")
    assert r and len(r["players"]) == 5 and r["summary"]["finished"]


# ── 通信 ──
@pytest.fixture
def served(tmp_path):
    """本物のポートで立てたサーバー"""
    import threading
    runs = tmp_path / "runs"
    (runs / "a" / "system").mkdir(parents=True)
    (runs / "a" / "system" / "result.json").write_text('{"winner": "wolf"}', encoding="utf-8")
    (runs / "a" / "system" / "frames.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "secret.json").write_text("{}", encoding="utf-8")
    loop, box, up = asyncio.new_event_loop(), {}, threading.Event()

    async def main():
        def ready(port):
            box["port"] = port
            up.set()
        box["task"] = asyncio.current_task()
        try:
            await Server(Room(seed=1), runs).serve("127.0.0.1", 0, ready)
        except asyncio.CancelledError:
            pass

    th = threading.Thread(target=lambda: loop.run_until_complete(main()), daemon=True)
    th.start()
    assert up.wait(5)
    yield box["port"]
    loop.call_soon_threadsafe(box["task"].cancel)
    th.join(5)


def status(port, path, **headers) -> int:
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers), timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_pages_and_records_are_served_but_nothing_outside(served):
    assert status(served, "/") == 200 and status(served, "/app.js") == 200 and status(served, "/runs/a/system/result.json") == 200
    for bad in ("/../config.py", "/%2e%2e/config.py", "/runs/../secret.json", "/runs/%2e%2e/secret.json", "/runs//etc/passwd", "/.env"):
        assert status(served, bad) == 404, bad


def test_other_sites_cannot_open_the_socket(served):
    ws = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version": "13"}
    assert status(served, "/ws", Origin="http://example.com", **ws) == 403
