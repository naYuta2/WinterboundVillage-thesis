"""ブラウザだけで動く版：まとめたコードだけで、部屋が動くこと（本物の Pyodide は使わない）"""
import json
import subprocess
import sys
import zipfile

import pytest

from fuyugomori.standalone import NEEDED, STDLIB, build


@pytest.fixture
def pyodide(tmp_path):
    d = tmp_path / "package"
    d.mkdir()
    for n in NEEDED:
        (d / n).write_text("x", encoding="utf-8")
    with zipfile.ZipFile(d / STDLIB, "w") as z:
        for n in ("os.py", "encodings/utf_8.py", "encodings/big5.py", "unittest/case.py"):
            z.writestr(n, "# text")
    return d


def test_the_packed_code_runs_a_room_by_itself(tmp_path, pyodide):
    out = tmp_path / "site"
    build(out, pyodide)
    engine = json.loads((out / "engine.json").read_text(encoding="utf-8"))
    for path, text in engine["files"].items():
        f = tmp_path / "game" / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    code = ("from fuyugomori.room import Room; r = Room(); c = r.connect(); r.receive(c, {'t': 'hello'}); r.receive(c, {'t': 'start'}); "
            "[r.tick() for _ in range(5)]; print(r.phase, r.session.game.phase)")
    got = subprocess.run([sys.executable, "-c", code], cwd=tmp_path / "game", capture_output=True, text=True, timeout=30)
    assert got.stdout.split() == ["game", "plan"], got.stderr
    assert set(json.loads((out / "pyodide" / "stdlib.json").read_text(encoding="utf-8"))) == {"os.py", "encodings/utf_8.py"}
    assert 'data-engine="worker"' in (out / "index.html").read_text(encoding="utf-8")


def test_it_does_not_overwrite_a_folder(tmp_path, pyodide):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "mine.txt").write_text("だいじ", encoding="utf-8")
    with pytest.raises(FileExistsError):
        build(tmp_path / "site", pyodide)
