// 部屋とのやりとり。ふつうは WebSocket。ブラウザだけで動く版では Worker（中で同じ Python を動かす）
export function connect({ onMessage, onState }) {
  const key = 'fuyugomori-token';
  const store = { get: () => { try { return sessionStorage.getItem(key); } catch { return null; } }, set: v => { try { sessionStorage.setItem(key, v); } catch { /* 保存できない環境では、読み込み直すと別の席になる */ } } };
  const receive = m => { if (m.t === 'static') store.set(m.token); onMessage(m); };
  if (document.documentElement.dataset.engine === 'worker') {
    const w = new Worker(new URL('./worker.js', import.meta.url));
    onState('loading', '');
    w.onmessage = e => {
      const m = e.data;
      if (m.t === 'progress') onState('loading', m.text);
      else if (m.t === 'ready') { onState('open'); w.postMessage(JSON.stringify({ t: 'hello', token: '' })); }
      else if (m.t === 'failed') onState('failed', m.text);
      else for (const x of m.out) receive(x);
    };
    w.onerror = e => onState('failed', e.message || '読み込めませんでした');
    return { send: m => w.postMessage(JSON.stringify(m)), local: true };
  }
  let ws, wait = 500;
  const open = () => {
    onState('loading', 'サーバーにつないでいます');
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
    ws.onopen = () => { wait = 500; onState('open'); ws.send(JSON.stringify({ t: 'hello', token: store.get() })); };
    ws.onmessage = e => receive(JSON.parse(e.data));
    ws.onclose = () => { onState('lost', 'サーバーとの接続が切れました。つなぎ直しています'); setTimeout(open, wait); wait = Math.min(5000, wait * 2); };
  };
  open();
  return { send: m => { if (ws.readyState === 1) ws.send(JSON.stringify(m)); }, local: false };
}
