"""マップ・視野・当たり判定"""
import math

import pytest

from fuyugomori.game import CHORES
from fuyugomori.village import Village

ROOM = """[terrain]
###########
#....#....#
#....#....#
#....b....#
#.........#
###########
[places]
aaaaaaaaaaa
aaaaaaaaaaa
aaaaaaaaaaa
aaaaaaaaaaa
aaaaaaaaaaa
aaaaaaaaaaa
[legend]
{"places": {"a": "部屋"}, "stations": {}, "bells": [], "seats": []}
"""


@pytest.fixture
def room():
    return Village(ROOM, "room")


def test_wall_hides_but_low_things_do_not(room):
    assert not room.can_see(2.5, 1.5, 8.5, 1.5, 8)            # 壁の向こう
    assert room.can_see(2.5, 3.5, 8.5, 3.5, 8)                # 低い物は、通れないが見通せる
    assert room.can_see(2.5, 4.5, 8.5, 4.5, 8)                # 何もない


def test_sight_has_a_limit(room):
    assert room.can_see(1.5, 4.5, 6.4, 4.5, 5)
    assert not room.can_see(1.5, 4.5, 7.5, 4.5, 5)


def test_sight_is_mutual(village):
    """遮る物の判定は、どちらから見ても同じ"""
    import random
    rng = random.Random(3)
    free = [(x + .5, y + .5) for y in range(village.h) for x in range(village.w) if not village.solid(x, y)]
    for _ in range(400):
        (ax, ay), (bx, by) = rng.sample(free, 2)
        assert village.can_see(ax, ay, bx, by, 8) == village.can_see(bx, by, ax, ay, 8)


def test_body_never_enters_a_wall(room):
    x, y = 2.5, 1.5
    for _ in range(100):
        x, y = room.slide(x, y, .15, .03, .3)
    assert x <= 5 - .3 + 1e-6 or y >= 3                       # 壁で止まるか、壁に沿って下へすべる
    assert not room.solid(int(x), int(y))


def test_every_station_and_bell_is_reachable(village):
    seat = village.seats[0]
    for s in [*village.stations.values(), *village.bells]:
        assert math.isfinite(village.distance(*seat, s.x, s.y)), s.label
        x, y = village.beside(s, *seat)
        assert math.hypot(x - s.x, y - s.y) <= 1.3 and not village.solid(int(x), int(y)), s.label


def test_chores_use_known_stations(village):
    for k in CHORES.values():
        assert k.src in village.stations and k.dst in village.stations
        a, b = village.stations[k.src], village.stations[k.dst]
        assert a.place != b.place                             # 運ぶあいだに、人とすれ違う


def test_twelve_seats_do_not_touch_walls(village):
    assert len(village.seats) == 12
    for x, y in village.seats:
        assert village.slide(x, y, 0, 0, .3) == (x, y)


def test_path_goes_around_the_wall(room):
    path = room.path(2.5, 1.5, 8.5, 1.5, .3)
    assert path and max(y for _, y in path) > 4               # 下を回る
