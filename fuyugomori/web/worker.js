// ブラウザだけで動く版：Python（Pyodide）を Worker の中で動かし、サーバーの代わりに部屋（room.py）を進める。
// standalone.py が作るフォルダの中でだけ使う（engine.json と pyodide/ が要る）
const at = p => new URL(p, self.location.href).href;
const say = text => postMessage({ t: 'progress', text });

let got = 0, total = 1;
const plain = self.fetch.bind(self);
self.fetch = async (...a) => {                         // Pyodide の読み込みの進み具合を数える
  const r = await plain(...a);
  if (!r.ok || !r.body) return r;
  const count = new TransformStream({ transform(chunk, c) { got += chunk.length; say(`ゲームを読み込んでいます（${Math.min(99, Math.round(got / total * 100))}%）`); c.enqueue(chunk); } });
  return new Response(r.body.pipeThrough(count), { status: r.status, headers: r.headers });
};

const SETUP = `
import json, os, sys
for path, text in json.loads(files).items():
    os.makedirs(os.path.dirname("/game/" + path), exist_ok=True)
    with open("/game/" + path, "w", encoding="utf-8") as f:
        f.write(text)
sys.path.insert(0, "/game")
from fuyugomori.room import Room
room = Room()
me = room.connect()

def flush():
    out, room.out = room.out, []
    return json.dumps([m for _, m in out], ensure_ascii=False) if out else ""

def receive(text):
    room.receive(me, json.loads(text))
    return flush()

def tick():
    room.tick()
    return flush()
`;

let receive = null;
const waiting = [];
const post = text => { if (text) postMessage({ out: JSON.parse(text) }); };
self.onmessage = e => { if (receive) post(receive(e.data)); else waiting.push(e.data); };

(async () => {
  say('ゲームを読み込んでいます');
  const engine = await (await plain(at('./engine.json'))).json();
  total = engine.bytes;
  importScripts(at('./pyodide/pyodide.js'));
  const lib = self.fetch(at('./pyodide/stdlib.json')).then(r => r.json());
  const fsInit = async FS => {                         // 標準ライブラリは、zip ではなくファイルのまま置く
    for (const [path, text] of Object.entries(await lib)) { const f = `/lib/python3.13/${path}`; FS.mkdirTree(f.slice(0, f.lastIndexOf('/'))); FS.writeFile(f, text); }
  };
  const py = await loadPyodide({ indexURL: at('./pyodide/'), stdLibURL: URL.createObjectURL(new Blob([])), fsInit });
  say('村を用意しています');
  py.globals.set('files', JSON.stringify(engine.files));
  py.runPython(SETUP);
  receive = py.globals.get('receive');
  const tick = py.globals.get('tick');
  postMessage({ t: 'ready' });
  for (const m of waiting.splice(0)) post(receive(m));
  let due = performance.now(), stopped = false;
  const loop = () => {
    if (stopped) return;
    try { post(tick()); } catch (err) { stopped = true; postMessage({ t: 'failed', text: `試合が止まりました：${String(err.message || err).trim().split('\n').pop()}` }); return; }
    due += 50;
    const now = performance.now();
    if (now > due + 250) due = now;                    // 遅れたら、まとめて追いつこうとせずに、そこから数え直す
    setTimeout(loop, Math.max(0, due - now));
  };
  loop();
})().catch(err => postMessage({ t: 'failed', text: String(err.message || err).split('\n').pop() }));
