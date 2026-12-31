"""コマンド：

    python3 -m fuyugomori                      ブラウザで遊ぶ（ボットが相手）
    python3 -m fuyugomori play --llm wolves    人狼を LLM にして、人間が遊ぶ
    python3 -m fuyugomori run -n 20            画面なしで、ボットだけの試合を 20 回
    python3 -m fuyugomori run --llm all        画面なしで、全員 LLM の試合を 1 回
    python3 -m fuyugomori show <記録のフォルダ>  試合の正解（truth.md）を表示
    python3 -m fuyugomori lies <記録のフォルダ>  寄り合いの発言を、本人の記録と照らして嘘を判定する（lies.py）

play と run は --config 条件.json と --set 名前=値 で設定を変えられる（設定は config.py）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Optional

from . import lies
from .config import Config, load_config

DEFAULT_RUNS = Path("runs_fuyugomori")


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", help="設定の JSON ファイル（書いた項目だけ変わる）")
    p.add_argument("--set", action="append", default=[], metavar="名前=値", help="設定を 1 つ変える（何回でも）")
    p.add_argument("--seed", type=int, help="くじの種。同じ種なら、ボットだけの試合は毎回同じになる")
    p.add_argument("--out", type=Path, default=DEFAULT_RUNS, help=f"記録を置くフォルダ（既定 {DEFAULT_RUNS}）")
    p.add_argument("--llm", default="none", help="LLM に任せる人：none / all / wolves / villagers / 名前をカンマ区切り")
    p.add_argument("--model", help="LLM のモデル名（既定は環境変数 FUYU_MODEL、なければ gpt-6-luna）")
    p.add_argument("--wolf-model", help="人狼だけ別のモデルにする")
    p.add_argument("--base-url", help="OpenAI 互換の呼び出し先（既定は環境変数 OPENAI_BASE_URL、なければ OpenAI）")
    p.add_argument("--effort", help="考える量（reasoning_effort。使えるモデルだけ）")
    p.add_argument("--temperature", type=float)
    p.add_argument("--env-file", help="API キーを読む .env（既定は .env と scripts/.env のうち、あるもの）")
    p.add_argument("--prompts", type=Path, help="プロンプトのフォルダ（既定は fuyugomori/prompts）")


def _factory(args: argparse.Namespace):
    """--llm の指定から、操作役を作る関数を返す（LLM を使わなければ None）"""
    if args.llm == "none":
        return None
    from .players.llm import LlmSettings, llm_factory
    return llm_factory(args.llm, LlmSettings.from_args(args))


def cmd_play(args: argparse.Namespace) -> int:
    from .room import Room
    from .server import run
    cfg = load_config(args.config, args.set)
    out = None if args.no_log else args.out
    if out:
        out.mkdir(parents=True, exist_ok=True)
    room = Room(cfg, run_root=out, seed=args.seed, factory=_factory(args), wait_for_llm=args.wait_llm)

    def ready(port: int) -> None:
        url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{port}/"
        print(f"冬ごもりの村： {url}  （止めるときは Ctrl+C）", flush=True)
        if not args.no_browser:
            webbrowser.open(url)

    run(room, args.host, args.port, out, ready)
    return 0


def _one(job: tuple[dict, int, Optional[str], bool]) -> dict:
    from .config import make_config
    from .session import Session
    values, seed, run_dir, frames = job
    return {"seed": seed, **Session(make_config(values), seed=seed, run_dir=run_dir, frames=frames).run()}


def cmd_run(args: argparse.Namespace) -> int:
    from .session import Session
    cfg = load_config(args.config, args.set)
    first = args.seed if args.seed is not None else 0
    batch = None if args.no_log else args.out / f"{time.strftime('%Y%m%d_%H%M%S')}_{'bot' if args.llm == 'none' else 'llm'}"
    dirs = {s: str(batch / f"s{s:04d}") if batch else None for s in range(first, first + args.n)}
    t0, results = time.time(), []

    def done(r: dict) -> None:
        results.append(r)
        who = {"villager": "村人", "wolf": "人狼", "": "勝者なし"}[r["winner"]]
        note = f"  LLM {r['llm_calls']} 回・失敗 {r['llm_failures']} 回" if "llm_calls" in r else ""
        print(f"[{len(results)}/{args.n}] 種 {r['seed']}：{who}（{r['reason']}） {r['days']} 日・襲撃 {r['kills']}・寄り合い {r['meetings']}{note}", flush=True)

    if args.llm == "none":
        jobs = [(cfg.to_dict(), s, d, not args.no_frames) for s, d in dirs.items()]
        if args.jobs > 1 and len(jobs) > 1:
            with ProcessPoolExecutor(args.jobs) as ex:
                for r in ex.map(_one, jobs):
                    done(r)
        else:
            for j in jobs:
                done(_one(j))
    else:
        make = _factory(args)
        for s, d in dirs.items():
            factories = {n: make for n in Session(cfg, seed=s).game.players}
            sess = Session(cfg, seed=s, factories=factories, run_dir=d, frames=not args.no_frames)
            if args.verbose:
                sess.listeners.append(_print_event)
            done({"seed": s, **sess.run()})
    print()
    print(table(results))
    if batch:
        (batch / "summary.json").write_text(json.dumps({"config": cfg.to_dict(), "llm": args.llm, "games": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n記録：{batch}（{time.time() - t0:.0f} 秒）")
    return 0


def _print_event(e: dict) -> None:
    if e["kind"] == "speech":
        print(f"    {e['who']}{'→' + e['to'] if e['to'] else ''}：{e['text']}", flush=True)
    elif e["kind"] in ("kill", "meeting_open", "exile", "dawn", "ballot"):
        from .record import _event_text
        print("  " + (f"投票 {e['votes']}" if e["kind"] == "ballot" else f"{e['day']}日目 {e['clock']} {_event_text(e)}"), flush=True)


def table(rs: list[dict]) -> str:
    """集計の表"""
    n = len(rs)
    if not n:
        return "試合がない"
    mean = lambda k: sum(r[k] for r in rs) / n                                  # noqa: E731
    out = sum(len(r["exiled"]) for r in rs)
    votes = sum(r["villager_votes"] for r in rs) or 1
    wins = Counter((r["winner"], r["reason"]) for r in rs)
    pct = lambda k: f"{wins[k]}（{wins[k] / n:.0%}）"                             # noqa: E731
    work = [r for r in rs if "reports" in r]                                    # 村全体の仕事（ver2）
    share = lambda a, b: f"{sum(r[a] for r in work)} / {sum(r[b] for r in work)}"      # noqa: E731
    rows = [("試合", f"{n}"), ("人狼の勝ち", pct(("wolf", "kill"))), ("村人の勝ち（仕事）" if work else "村人の勝ち（支度）", pct(("villager", "chores"))),
            ("村人の勝ち（追放）", pct(("villager", "exile"))), ("打ち切り", pct(("", "max_days"))),
            ("日数（平均）", f"{mean('days'):.1f}"), ("昼の長さの合計（平均・秒）" if work else "支度の時間（平均・秒）", f"{mean('seconds'):.0f}"),
            ("寄り合い（平均。うち鐘）", f"{mean('meetings'):.1f}（{mean('bell_meetings'):.1f}）"), ("襲撃（平均）", f"{mean('kills'):.1f}"),
            ("追放のうち人狼", f"{sum(r['wolves_exiled'] for r in rs)} / {out}"),
            ("村人の票のうち人狼に入った割合", f"{sum(r['villager_votes_on_wolf'] for r in rs) / votes:.0%}"),
            ("村人の票のうち棄権", f"{sum(r['villager_votes_abstain'] for r in rs) / votes:.0%}")]
    if work:
        rows += [("決まった朝の案のうち人狼の案", share("plans_adopted_wolf", "plans_adopted")), ("破棄（うち人狼）", f"{sum(r['discards'] for r in work)}（{sum(r['discards_by_wolves'] for r in work)}）"),
                 ("多く言った申告", share("reports_over", "reports")), ("うち人狼", share("reports_over_wolves", "reports_over"))]
    return "| 指標 | 値 |\n|---|---|\n" + "\n".join(f"| {a} | {b} |" for a, b in rows)


def cmd_show(args: argparse.Namespace) -> int:
    path = args.run / "system" / "truth.md"
    if not path.is_file():
        print(f"{path} がない", file=sys.stderr)
        return 1
    print(path.read_text(encoding="utf-8"))
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="fuyugomori", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("play", help="ブラウザで遊ぶ・観戦する・再生する")
    _common(p)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 にすると、同じネットワークの人もつながる")
    p.add_argument("--port", type=int, default=8137)
    p.add_argument("--no-browser", action="store_true", help="ブラウザを自動で開かない")
    p.add_argument("--no-log", action="store_true", help="記録を残さない")
    p.add_argument("--wait-llm", action="store_true", help="LLM が考えている間、村の時計を止める")
    p.set_defaults(func=cmd_play)
    r = sub.add_parser("run", help="画面なしで続けて回す")
    _common(r)
    r.add_argument("-n", type=int, default=1, help="試合の数（種は --seed から 1 ずつ増える）")
    r.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1), help="同時に回す数（ボットだけのとき）")
    r.add_argument("--no-log", action="store_true", help="記録を残さず、集計だけ出す")
    r.add_argument("--no-frames", action="store_true", help="再生用の記録（frames.jsonl）を残さない")
    r.add_argument("--verbose", action="store_true", help="LLM の試合の発言と出来事を、その場で表示する")
    r.set_defaults(func=cmd_run)
    s = sub.add_parser("show", help="試合の正解を表示する")
    s.add_argument("run", type=Path)
    s.set_defaults(func=cmd_show)
    j = sub.add_parser("lies", help="寄り合いの発言の嘘を判定する")
    lies.add_arguments(j)
    j.set_defaults(func=lies.main)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv.insert(0, "play")                          # コマンドを書かなければ、遊ぶ
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print(f"エラー：{e}", file=sys.stderr)
        return 2
