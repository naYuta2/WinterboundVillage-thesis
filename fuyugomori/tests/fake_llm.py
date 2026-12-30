"""OpenAI 互換の偽サーバー。LLM の操作役（players/llm.py）を、キーも料金もなしで確かめる。

聞かれた文の「次にできること」から 1 つ選んだり、決まった文を話したりするだけで、考えてはいない。

    python3 -m fuyugomori.tests.fake_llm 9000        # 別の端末で
    python3 -m fuyugomori run --llm all --base-url http://127.0.0.1:9000/v1
"""

from __future__ import annotations

import json
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional


class FakeLlm(ThreadingHTTPServer):
    """trouble(何回目か, 届いた body) が (状態番号, 本文, ヘッダ) か、返事の文を返したら、それをそのまま返す"""

    daemon_threads = True

    def __init__(self, port: int = 0, delay: float = 0.0, seed: int = 0, trouble: Optional[Callable[[int, dict], object]] = None):
        super().__init__(("127.0.0.1", port), Handler)
        self.delay, self.trouble = delay, trouble
        self.rng = random.Random(seed)
        self.seen: list[dict] = []
        self.keys: list[str] = []
        self.lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def __enter__(self) -> "FakeLlm":
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.shutdown()
        self.server_close()

    def reply(self, body: dict) -> dict:
        user = next(m["content"] for m in body["messages"] if m["role"] == "user")
        if '{"claims": [' in body["messages"][0]["content"]:            # 嘘の判定（lies.py）の、主張の切り出し
            return {"claims": [{"kind": "other", "source": "self", "span": "偽の主張"}]}
        if "# 次にできること" in user:
            options = re.findall(r'^- do: "(\w+)"(?:, target: "([^"]+)")?', user.split("# 次にできること")[1], re.M)
            best = [o for o in options if o[0] in ("attack", "ring")] or [o for o in options if o[0] == "chore"][:1] or options
            do, target = self.rng.choice(best)
            return {"think": "偽の考え", "do": do, "target": target, "say": "こんにちは" if self.rng.random() < .1 else ""}
        if "# 鳴くこと" in user or "# 鳴きまね" in user:
            areas = re.findall(r"(\w+)（", user.split("- 方面：")[1].split("\n")[0])
            return {"think": "偽の考え", "area": self.rng.choice(areas), "band": self.rng.choice(user.split("選べる時間帯：")[1].split("\n")[0].split("、"))}
        if "の投票だ。" in user:
            names = re.search(r"選べるのは ([^。]+)。", user)[1].split("、")
            return {"think": "偽の考え", "vote": self.rng.choice(names + ["棄権"])}
        return {"think": "偽の考え", "say": f"偽の発言 {self.rng.randrange(1000)}", "to": ""}


class Handler(BaseHTTPRequestHandler):
    server: FakeLlm

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s = self.server
        with s.lock:
            s.seen.append(body)
            s.keys.append(self.headers.get("Authorization", ""))
            n = len(s.seen)
            odd = s.trouble(n, body) if s.trouble else None
            text = odd if isinstance(odd, str) else json.dumps(s.reply(body), ensure_ascii=False)
        time.sleep(s.delay)
        if isinstance(odd, tuple):
            return self._send(*odd)
        self._send(200, json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}), {})

    def _send(self, code: int, text: str, headers: dict) -> None:
        data = text.encode()
        self.send_response(code)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(data)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    with FakeLlm(int(sys.argv[1]) if len(sys.argv) > 1 else 9000, delay=float(sys.argv[2]) if len(sys.argv) > 2 else 0.3) as f:
        print(f"偽の LLM： {f.url}", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
