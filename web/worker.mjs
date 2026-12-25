// Web 版の計算と保存（Web Worker）。画面（backend.js）から API の呼び出しを受け、1つずつ順に処理する。
// 保存したビルド・手持ちのモジュール・ジョブの結果・ローテーションのプールは IndexedDB に「場所 → 中身」で残す。
// `{ start, job }` で始めると、API は受けず、最適化か価値表のジョブを1つだけ回して結果を返す（計算中も画面の操作を待たせないため、
// backend.js がジョブごとに別の Worker として作り、終わったら捨てる）。
// `{ start, pool: true }` で始めると、ジョブの Worker から渡された仕事のまとまりを回すだけの Worker になる（`Pool`）。

const version = new URL(self.location.href).search;
const asset = (name) => new URL(name + version, self.location.href);

const DB = "resosim";
const STORE = "files";
// 保存したファイルを読み書きする API。呼ぶ前に IndexedDB の中身を Python のメモリ上のフォルダへ戻す（ほかのタブの変更も入る）
const STORED = /^\/api\/(builds|conditions|modules|jobs|rotation_pools)(\/|$)/;

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function transaction(db, mode, work) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode);
    const result = work(tx.objectStore(STORE));
    tx.oncomplete = () => resolve(result);
    tx.onerror = tx.onabort = () => reject(tx.error);
  });
}

async function readFiles(db) {
  const [keys, values] = await transaction(db, "readonly", (store) => [store.getAllKeys(), store.getAll()]);
  return Object.fromEntries(keys.result.map((key, i) => [key, values.result[i]]));
}

function writeFiles(db, files) {
  return transaction(db, "readwrite", (store) => {
    for (const [name, text] of Object.entries(files)) {
      if (text === null) store.delete(name);
      else store.put(text, name);
    }
  });
}

async function fetchBytes(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url.pathname} を読めません（HTTP ${response.status}）`);
  return response.arrayBuffer();
}

async function load(pyodideDir, onStage) {
  const indexURL = new URL(pyodideDir, self.location.href).href;
  const [{ boot }, { loadPyodide }, app, wasm] = await Promise.all([
    import(asset("runtime.mjs").href), import(`${indexURL}pyodide.mjs`),
    fetchBytes(asset("app.zip")), fetchBytes(asset("resosim.wasm")),
  ]);
  return boot({ loadPyodide, indexURL, app, wasm, onStage });
}

// 計算を分ける Worker の集まり。数は backend.js が決める
class Pool {
  constructor(pyodideDir, onProgress, size) {
    this.size = size;
    this.queue = [];
    this.alive = this.size;
    this.idle = [];
    for (let i = 0; i < this.size; i++) this.add(pyodideDir, onProgress);
  }

  add(pyodideDir, onProgress) {
    const worker = new Worker(self.location.href, { type: "module" });
    const drop = (message) => {
      worker.terminate();
      this.alive -= 1;
      this.idle = this.idle.filter((other) => other !== worker);
      // 仕事の途中で止まったら結果がそろわない。始められなかっただけなら、残りの Worker で回す
      if (worker.task) worker.task.reject(new Error(message));
      if (!this.alive) for (const task of this.queue.splice(0)) task.reject(new Error(message));
    };
    worker.onmessage = ({ data }) => {
      if ("progress" in data) { onProgress(data.progress); return; }
      if (data.failed) { drop(data.failed); return; }
      if (data.result) worker.task.resolve(data.result);
      worker.task = null;
      this.idle.push(worker);
      this.next();
    };
    worker.onerror = (event) => drop(event.message || "計算を分ける Web Worker を始められません");
    worker.postMessage({ start: pyodideDir, pool: true });
  }

  next() {
    while (this.queue.length && this.idle.length) {
      const worker = this.idle.pop();
      worker.task = this.queue.shift();
      worker.postMessage({ bundle: worker.task.bundle });
    }
  }

  run(bundles) {
    if (!this.alive) return Promise.reject(new Error("計算を分ける Web Worker がありません"));
    const results = Array.from(bundles, (bundle) => new Promise((resolve, reject) => {
      this.queue.push({ bundle, resolve, reject });
    }));
    this.next();
    return Promise.all(results);
  }
}

// ジョブの Worker に頼まれた仕事のまとまりを1つずつ回す
async function servePool(pyodideDir) {
  const { pyodide, combat } = await load(pyodideDir, () => {});
  const runBundle = pyodide.pyimport("webapp.web_backend").run_bundle;
  let runs = 0;
  combat.onRun = (count) => { runs += count; };
  self.onmessage = ({ data }) => {
    try {
      const reply = runBundle(data.bundle);
      const result = reply.toJs();
      reply.destroy();
      if (runs) self.postMessage({ progress: runs });
      runs = 0;
      self.postMessage({ result }, [result.buffer]);
    } catch (error) {
      self.postMessage({ failed: String((error && error.message) || error) });
    }
  };
  self.postMessage({ ready: true });
}

// 最適化が出発点の候補にするローテーションのプール（ファイル名 → 中身）。始めるときのものを読む
async function readPools() {
  let db = null;
  try { db = await openDatabase(); } catch (error) { return {}; }
  const folder = "rotation_pool/";
  const files = Object.entries(await readFiles(db)).filter(([name]) => name.startsWith(folder));
  db.close();
  return Object.fromEntries(files.map(([name, text]) => [name.slice(folder.length), text]));
}

async function runJob(pyodideDir, job) {
  const log = (text) => self.postMessage({ log: `${text}\n` });
  // 進み具合: 回したシミュレーションの本数
  let runs = 0;
  let sent = 0;
  const progress = (count) => {
    runs += count;
    if (Date.now() - sent < 500) return;
    sent = Date.now();
    self.postMessage({ progress: runs });
  };
  // Python を止めて結果を待つ仕組み（JSPI）が無いブラウザでは分けない
  const pool = "Suspending" in WebAssembly && job.workers > 1
    ? new Pool(pyodideDir, progress, job.workers) : undefined;
  const { pyodide, combat } = await load(pyodideDir, () => {});
  pyodide.setStdout({ batched: log });
  pyodide.setStderr({ batched: log });
  combat.onRun = progress;
  const run = pyodide.pyimport("webapp.web_backend").run_job;
  const text = JSON.stringify(job.kind === "optimize" ? { ...job, pools: await readPools() } : job);
  const done = pool ? await run.callPromising(text, "/tmp/job", pool) : run(text);
  self.postMessage({ done: JSON.parse(done) });
}

async function start(pyodideDir) {
  const { backend } = await load(pyodideDir, (text) => self.postMessage({ stage: text }));
  // IndexedDB を使えないブラウザ（一部のプライベートウィンドウなど）では、閉じるまでの間だけ覚える
  let db = null;
  try { db = await openDatabase(); } catch (error) { /* db なしで続ける */ }
  self.postMessage({ ready: true, persistent: db !== null });
  return { backend, db };
}

async function handle({ backend, db }, { method, path, body }) {
  const stored = db !== null && STORED.test(path);
  if (stored) backend.load_files(JSON.stringify(await readFiles(db)));
  const result = JSON.parse(backend.handle(method, path, body ?? null));
  if (stored && Object.keys(result.files).length) {
    try { await writeFiles(db, result.files); } catch (error) {
      return { status: 507, data: { error: `ブラウザに保存できませんでした（${error && error.message}）` } };
    }
  }
  return { status: result.status, data: result.data };
}

let ready = null;
let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  if (data.job) {
    runJob(data.start, data.job).catch((error) => self.postMessage({ failed: String((error && error.message) || error) }));
    return;
  }
  if (data.pool) {
    servePool(data.start).catch((error) => self.postMessage({ failed: String((error && error.message) || error) }));
    return;
  }
  if (data.start) {
    ready = start(data.start);
    ready.catch((error) => self.postMessage({ failed: String((error && error.message) || error) }));
    return;
  }
  queue = queue.then(async () => {
    let reply;
    try { reply = await handle(await ready, data); } catch (error) {
      reply = { status: 500, data: { error: String((error && error.message) || error) } };
    }
    self.postMessage({ id: data.id, ...reply });
  });
};
