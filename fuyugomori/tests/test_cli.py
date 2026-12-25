"""コマンド"""
import json

import pytest

from fuyugomori import cli


@pytest.mark.parametrize("argv", [[], ["--port", "8405", "--no-browser"], ["play", "--host", "0.0.0.0"]])
def test_play_is_the_default_command(monkeypatch, argv):
    got = []
    monkeypatch.setattr(cli, "cmd_play", lambda a: got.append(a) or 0)
    assert cli.main(argv) == 0 and got[0].cmd == "play"


def test_run_writes_records_and_a_summary(tmp_path, capsys):
    assert cli.main(["run", "-n", "2", "--jobs", "1", "--out", str(tmp_path), "--set", "players=5", "--set", "wolves=1"]) == 0
    batch = next(tmp_path.iterdir())
    s = json.loads((batch / "summary.json").read_text(encoding="utf-8"))
    assert [g["seed"] for g in s["games"]] == [0, 1] and s["config"]["players"] == 5
    assert cli.main(["show", str(batch / "s0000")]) == 0 and "試合の正解" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["run", "--set", "nazo=1"], ["run", "--set", "players=99"], ["run", "--llm", "dareka", "--base-url", "http://127.0.0.1:9"], ["run", "--config", "nai.json"]])
def test_mistakes_are_reported_without_a_traceback(argv, capsys):
    assert cli.main(argv) == 2 and capsys.readouterr().err.startswith("エラー：")
