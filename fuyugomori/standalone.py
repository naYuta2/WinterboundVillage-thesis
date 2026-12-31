"""ブラウザだけで動く版を作る。できたフォルダを Web サーバーに置けば、Python のない端末でも、ボットを相手に遊べる。

    npm pack pyodide@0.29.5 && tar xzf pyodide-0.29.5.tgz          # Pyodide（ブラウザで動く Python）を取る
    python3 -m fuyugomori.standalone <できあがりのフォルダ> --pyodide package

中で動くのは同じゲームのコード。記録・再生・LLM・ほかの人との対戦は、サーバーが要るので使えない。
"""

from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEEDED = ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "pyodide-lock.json")
STDLIB = "python_stdlib.zip"            # 標準ライブラリ。zip を配れない置き場所があるので、中のテキストを stdlib.json に並べて渡す
UNUSED = {"unittest", "_pyrepl", "multiprocessing", "wsgiref", "xml", "xmlrpc", "ctypes", "pydoc.py", "doctest.py", "pickletools.py", "turtle.py", "__phello__"}
CODECS = {"__init__.py", "aliases.py", "ascii.py", "latin_1.py", "utf_8.py", "idna.py", "raw_unicode_escape.py", "unicode_escape.py"}
LEFT_OUT = {"cli.py", "__main__.py", "server.py", "standalone.py", "llm.py", "lies.py", "lies_work.py"}
SEARCH = ('<meta name="claude:search" content="冬ごもりの村：雪に閉ざされる村で冬支度をしながら、人のふりをした人狼を探す 2D の人狼ゲーム（正体隠匿ゲーム、werewolf / social deduction game）。'
          'ボットを相手に村人か人狼で遊ぶか、観戦する。夜の雪景色を見下ろす画面で、見える範囲だけが灯りに照らされる。">')


def stdlib(path: Path) -> dict[str, str]:
    out = {}
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            top, _, rest = i.filename.partition("/")
            if i.is_dir() or not i.filename.endswith(".py") or top in UNUSED or (top == "encodings" and rest not in CODECS):
                continue
            out[i.filename] = z.read(i).decode("utf-8")
    return out


def build(out: Path, pyodide: Path) -> None:
    missing = [n for n in (*NEEDED, STDLIB) if not (pyodide / n).is_file()]
    if missing:
        raise FileNotFoundError(f"{pyodide} に {'、'.join(missing)} がない")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} は空ではない")
    shutil.copytree(HERE / "web", out, dirs_exist_ok=True)
    (out / "pyodide").mkdir()
    for n in NEEDED:
        shutil.copyfile(pyodide / n, out / "pyodide" / n)
    code = [p for p in sorted(HERE.rglob("*.py")) if "tests" not in p.parts and p.name not in LEFT_OUT] + sorted((HERE / "maps").glob("*.txt"))
    files = {p.relative_to(HERE.parent).as_posix(): p.read_text(encoding="utf-8") for p in code}
    (out / "pyodide" / "stdlib.json").write_text(json.dumps(stdlib(pyodide / STDLIB), ensure_ascii=False), encoding="utf-8")
    size = sum((out / "pyodide" / n).stat().st_size for n in ("pyodide.asm.wasm", "stdlib.json", "pyodide-lock.json"))
    (out / "engine.json").write_text(json.dumps({"bytes": size, "files": files}, ensure_ascii=False), encoding="utf-8")
    page = out / "index.html"
    html = page.read_text(encoding="utf-8")
    new = html.replace('<html lang="ja">', '<html lang="ja" data-engine="worker">').replace("</title>\n", f"</title>\n{SEARCH}\n", 1)
    assert "data-engine" in new and "claude:search" in new
    page.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pyodide", type=Path, required=True, help="pyodide の npm パッケージを開いたフォルダ")
    a = ap.parse_args()
    build(a.out, a.pyodide)
    print(f"{a.out}：{sum(p.stat().st_size for p in a.out.rglob('*') if p.is_file()) / 1e6:.1f} MB")
