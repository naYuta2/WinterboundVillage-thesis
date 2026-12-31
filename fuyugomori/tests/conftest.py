import pytest

from fuyugomori.config import Config, make_config
from fuyugomori.game import Command, Game
from fuyugomori.village import Village

V1 = {"shared_work": False}        # ver1 の決まり（一人ずつの支度・証言）


@pytest.fixture(scope="session")
def village() -> Village:
    return Village.load("village")


@pytest.fixture
def make_game():
    """配役と設定を決めて始めた試合。既定は村人 3・人狼 1"""
    def make(roles=None, **cfg) -> Game:
        roles = roles or {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager"}
        wolves = sum(r == "wolf" for r in roles.values())
        g = Game(make_config({**V1, "players": len(roles), "wolves": wolves, **cfg}), names=list(roles), roles=roles, seed=1)
        g.start()
        return g
    return make


def put(g: Game, **where) -> None:
    """人を置く。put(g, アキラ=(31, 22))"""
    for name, (x, y) in where.items():
        p = g.players[name]
        p.x, p.y = x, y
    g.step({})


def run(g: Game, ticks: int, **cmd) -> None:
    """同じ操作を続ける（寄り合いになったら止まる）"""
    for _ in range(ticks):
        if g.phase != "day":
            return
        g.step({n: Command(**c) for n, c in cmd.items()})


def to_beast(g: Game, name: str) -> None:
    g.players[name].cooldown = 0
    g.step({name: Command(act="change")})
    run(g, round(g.cfg.change_seconds * 20) + 1)
    assert g.players[name].form == "beast"


assert Config().check()
