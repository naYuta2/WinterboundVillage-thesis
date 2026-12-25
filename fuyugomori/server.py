"""画面のファイルを配り、WebSocket で部屋（room.py）とつなぐサーバー。標準ライブラリだけで動く。

    GET /                 遊ぶ画面
    GET /ws               WebSocket（JSON を 1 件ずつ）
    GET /api/runs         記録した試合の一覧（再生用）
    GET /runs/<名前>/…    記録のファイル（再生用。runs フォルダの中だけ）

既定では自分の PC からだけつながる（127.0.0.1）。同じ部屋の人と遊ぶときは --host 0.0.0.0。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import sys
import traceback
import urllib.parse
from pathlib import Path
from typing import Optional

from .config import DT
from .room import Room

WEB = Path(__file__).resolve().parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".jsonl": "application/x-ndjson; charset=utf-8", ".md": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 64 * 1024


class Server:
    def __init__(self, room: Room, run_root: Optional[Path] = None):
        self.room = room
        self.run_root = Path(run_root).resolve() if run_root else None
        self.sockets: dict[int, asyncio.StreamWriter] = {}

    async def serve(self, host: str, port: int, on_ready=None) -> None:
        server = await asyncio.start_server(self._client, host, port)
        loop = asyncio.create_task(self._loop())
        if on_ready:
            on_ready(server.sockets[0].getsockname()[1])
        try:
            async with server:
                await server.serve_forever()
        finally:
            loop.cancel()

    async def _loop(self) -> None:
        """0.05 秒ごとに部屋を進める。遅れたら、まとめて追いつこうとせずに、そこから数え直す"""
        clock = asyncio.get_running_loop()
        due = clock.time()
        while True:
            try:
                self.room.tick()
            except Exception as e:  # noqa: BLE001  1 コマの失敗でサーバーごと落とさない。原因は必ず出す
                traceback.print_exc()
                self.room.paused = True
                for cid in self.sockets:
                    self.room.out.append((cid, {"t": "error", "text": f"試合が止まりました：{e}"}))
            self._flush()
            due += DT
            now = clock.time()
            if now > due + 0.25:
                due = now
            await asyncio.sleep(max(0.0, due - now))

    def _flush(self) -> None:
        out, self.room.out = self.room.out, []
        for cid, msg in out:
            w = self.sockets.get(cid)
            if w and not w.is_closing():
                if msg["t"] in ("snap", "frame", "prints") and w.transport.get_write_buffer_size() > 256 * 1024:
                    continue                            # 相手の回線が詰まっているときは、位置の知らせを間引く
                w.write(encode(json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode()))

    # ── 1 つの接続 ──
    async def _client(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 15)
            first, *rows = head.decode("latin-1").split("\r\n")
            method, target, _ = first.split(" ", 2)
            headers = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in rows if x)}
            path = urllib.parse.unquote(urllib.parse.urlsplit(target).path)
            if path == "/ws" and headers.get("upgrade", "").lower() == "websocket":
                await self._ws(r, w, headers)
            elif method not in ("GET", "HEAD"):
                self._reply(w, 405, b"")
            else:
                self._http(w, path)
            await w.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, asyncio.LimitOverrunError, ConnectionError, ValueError):
            pass
        finally:
            w.close()

    @staticmethod
    def _reply(w: asyncio.StreamWriter, code: int, body: bytes, kind: str = "text/plain; charset=utf-8") -> None:
        text = {200: "OK", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed"}[code]
        w.write(f"HTTP/1.1 {code} {text}\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
                "Cache-Control: no-cache\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n".encode() + body)

    def _http(self, w: asyncio.StreamWriter, path: str) -> None:
        if path == "/api/runs":
            return self._reply(w, 200, json.dumps(self._runs(), ensure_ascii=False).encode(), TYPES[".json"])
        root, rel = (self.run_root, path[len("/runs/"):]) if path.startswith("/runs/") else (WEB, path.lstrip("/") or "index.html")
        file = (root / rel).resolve() if root else None
        if file is None or not file.is_relative_to(root) or not file.is_file() or file.suffix not in TYPES:
            return self._reply(w, 404, b"not found")
        self._reply(w, 200, file.read_bytes(), TYPES[file.suffix])

    def _runs(self) -> list[dict]:
        out = []
        if self.run_root and self.run_root.is_dir():
            for d in sorted(self.run_root.rglob("system/result.json"), reverse=True)[:200]:
                run = d.parent.parent
                if (run / "system" / "frames.jsonl").is_file():
                    try:
                        res = json.loads(d.read_text(encoding="utf-8"))
                    except json.JSONDecodeError:
                        continue
                    out.append({"name": run.relative_to(self.run_root).as_posix(), "winner": res.get("winner"), "reason": res.get("reason"),
                                "days": res.get("days"), "meetings": res.get("meetings")})
        return out

    # ── WebSocket ──
    async def _ws(self, r: asyncio.StreamReader, w: asyncio.StreamWriter, headers: dict[str, str]) -> None:
        origin = headers.get("origin")
        if origin and urllib.parse.urlsplit(origin).netloc != headers.get("host"):     # よそのサイトのページからはつながせない
            return self._reply(w, 403, b"")
        accept = base64.b64encode(hashlib.sha1((headers["sec-websocket-key"] + GUID).encode()).digest()).decode()
        w.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        await w.drain()
        cid = self.room.connect()
        self.sockets[cid] = w
        try:
            while (msg := await receive(r, w)) is not None:
                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                try:
                    self.room.receive(cid, data)
                except Exception:  # noqa: BLE001  おかしな入力で接続を切らない
                    traceback.print_exc()
                self._flush()
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self.sockets.pop(cid, None)
            self.room.disconnect(cid)


def encode(data: bytes, op: int = 1) -> bytes:
    n = len(data)
    head = bytes([0x80 | op])
    if n < 126:
        return head + bytes([n]) + data
    return head + (struct.pack("!BH", 126, n) if n < 65536 else struct.pack("!BQ", 127, n)) + data


async def receive(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> Optional[bytes]:
    """1 件受け取る。閉じられたら None"""
    data = b""
    while True:
        a, b = await r.readexactly(2)
        op, n = a & 15, b & 127
        if n == 126:
            n = struct.unpack("!H", await r.readexactly(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", await r.readexactly(8))[0]
        if not b & 128 or n + len(data) > MAX_MESSAGE:
            raise ValueError("正しくないか、大きすぎる")
        mask = await r.readexactly(4)
        body = bytes(x ^ mask[i & 3] for i, x in enumerate(await r.readexactly(n)))
        if op == 8:
            w.write(encode(body, 8))
            return None
        if op == 9:
            w.write(encode(body, 10))
        elif op in (0, 1, 2):
            data += body
            if a & 128:
                return data


def run(room: Room, host: str, port: int, run_root: Optional[Path] = None, on_ready=None) -> None:
    try:
        asyncio.run(Server(room, run_root).serve(host, port, on_ready))
    except KeyboardInterrupt:
        print("\n終わります", file=sys.stderr)
