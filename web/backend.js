"use strict";
// Web 版: app.js の api() の呼び出しを、サーバーの代わりに Web Worker（worker.mjs）へ渡す。app.js より前に読む。
// 最適化と価値表のジョブは、別の Web Worker で1つずつ回す（待ち行列・ログ・中止はここが持ち、終わった結果だけを worker.mjs の側に残す）。
// 置き場所（Pyodide のフォルダ）は build_web.py が index.html の data-pyodide に書く。

(() => {
  const script = document.currentScript;
  const version = new URL(script.src).search;
  const waiting = new Map();
  let nextId = 1;
  let failure = null;

  const overlay = document.createElement("div");
  overlay.className = "web-loading";
  overlay.setAttribute("role", "status");
  const title = document.createElement("strong");
  title.textContent = "ResoSim を読み込んでいます";
  const stage = document.createElement("span");
  stage.textContent = "初回は約7MB をダウンロードします";
  overlay.append(title, stage);
  document.body.append(overlay);

  const RETRY = "ページを読み込み直すか、新しい版の Chrome・Edge・Firefox・Safari で開いてください";

  function fail(message, advice = RETRY) {
    failure = message;
    overlay.classList.add("failed");
    title.textContent = "読み込めませんでした";
    stage.textContent = `${message}。${advice}`;
    if (!overlay.isConnected) document.body.append(overlay);
    for (const { reject } of waiting.values()) reject(new Error(message));
    waiting.clear();
  }

  // Worker のファイルを読めないとき、ブラウザは理由を教えない。配信の側の原因（ファイルが無い・種類が違う）を調べて出す
  async function explain(url) {
    const message = "計算の部分（Web Worker）を始められません";
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) return fail(`${message}（worker.mjs が HTTP ${response.status}）`);
      const type = response.headers.get("Content-Type") || "なし";
      if (!/javascript/i.test(type)) {
        return fail(`${message}（サーバーが worker.mjs を JavaScript として返していません。種類: ${type}）`,
          "手元で見るときは python build_web.py --serve で配信してください");
      }
    } catch { /* 調べられなければ、いつもの文を出す */ }
    return fail(message);
  }

  let worker = null;
  const workerURL = new URL(`worker.mjs${version}`, script.src);
  try {
    if (location.protocol === "file:") {
      throw new Error("index.html を直接開いても動きません");
    }
    worker = new Worker(workerURL, { type: "module" });
    worker.onmessage = ({ data }) => {
      if (data.stage) { stage.textContent = `${data.stage}（初回は約7MB をダウンロードします）`; return; }
      if (data.failed) { fail(data.failed); return; }
      if (data.ready) {
        overlay.remove();
        document.documentElement.dataset.persistent = data.persistent ? "1" : "0";
        return;
      }
      const request = waiting.get(data.id);
      waiting.delete(data.id);
      if (!request) return;
      if (data.status < 400) request.resolve(data.data);
      else request.reject(new Error((data.data && data.data.error) || `エラー ${data.status}`));
    };
    worker.onerror = (event) => (event.message ? fail(event.message) : explain(workerURL));
    worker.postMessage({ start: script.dataset.pyodide });
  } catch (error) {
    fail(error.message, location.protocol === "file:" ? "python build_web.py --serve で配信して開いてください" : RETRY);
  }

  function call(path, options = {}) {
    if (failure) return Promise.reject(new Error(failure));
    return new Promise((resolve, reject) => {
      const id = nextId++;
      waiting.set(id, { resolve, reject });
      worker.postMessage({
        id, path, method: options.method || "GET", body: options.body ? JSON.stringify(options.body) : null,
      });
    });
  }

  // 計算を分ける Worker の数。自動なら1コアを画面に残す。Worker は1つ約200MB なので、メモリの少ない端末では減らす
  // （deviceMemory は GB。8以上をまとめて8と答えるブラウザと、答えないブラウザがあるので、8未満のときだけ見る）
  const cores = navigator.hardwareConcurrency || 2;
  const memory = navigator.deviceMemory || 8;
  // スマホ・タブレットは、使いすぎるとページごと閉じられるので2つまで（iPad は Mac と名乗るので、タッチの数で見分ける）
  const mobile = /Android|iPhone|iPad|iPod/.test(navigator.userAgent)
    || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const autoWorkers = Math.max(1, Math.min(cores - 1, memory < 8 ? memory * 2 : Infinity, mobile ? 2 : Infinity));

  // ---- 最適化と価値表のジョブ（このタブで始めたもの。始めた順） ----
  const jobs = [];
  const active = (job) => job.meta.status === "running" || job.meta.status === "queued";

  function addJob({ job, run }) {
    jobs.push({ meta: { ...job, status: "queued", progress: 0 }, run, log: "", worker: null, result: null });
    nextJob();
    return { ...jobs[jobs.length - 1].meta };
  }

  function nextJob() {
    if (jobs.some((job) => job.meta.status === "running")) return;
    const job = jobs.find((j) => j.meta.status === "queued");
    if (!job) return;
    job.meta.status = "running";
    job.meta.started = Date.now() / 1000;
    job.worker = new Worker(workerURL, { type: "module" });
    job.worker.onmessage = ({ data }) => {
      if (data.log) job.log += data.log;
      else if (data.progress) job.meta.progress = data.progress;
      else if (data.failed) endJob(job, "failed", data.failed);
      else if (data.done) saveJob(job, data.done);
    };
    job.worker.onerror = (event) => endJob(job, "failed", event.message || "計算の部分（Web Worker）を始められません");
    job.worker.postMessage({ start: script.dataset.pyodide, job: { ...job.run, workers: Math.min(job.run.workers || autoWorkers, cores) } });
  }

  function endJob(job, status, message) {
    if (job.worker) job.worker.terminate();
    job.worker = null;
    job.run = null;
    if (message) job.log += `${message}\n`;
    job.meta.status = status;
    job.meta.finished = Date.now() / 1000;
    if (status !== "succeeded") nextJob();   // 成功したときは、結果を残してから次へ（saveJob）
  }

  async function saveJob(job, { ok, pools, version: calculated, ...result }) {
    job.meta.version = calculated;   // 計算した版（履歴に出す）
    if (!ok) { endJob(job, "failed"); return; }
    job.result = result;
    Object.assign(job.meta, {
      has_values: Boolean(result.values), has_report: Boolean(result.report), has_result: Boolean(result.build),
    });
    endJob(job, "succeeded");
    try {
      await call(`/api/jobs/${job.meta.id}/save`, { method: "POST", body: { job: job.meta, log: job.log, pools, ...result } });
      jobs.splice(jobs.indexOf(job), 1);
    } catch (error) {
      job.log += `${error.message}\n`;   // 残せなければ、このタブを閉じるまでの間だけ見られる
    }
    nextJob();   // 次の最適化は、いま残したローテーションのプールを使う
  }

  async function jobList() {
    const saved = (await call("/api/jobs")).jobs;
    const known = new Set(saved.map((job) => job.id));
    const mine = jobs.filter((job) => !known.has(job.meta.id));
    return {
      jobs: [...mine.map((job) => ({ ...job.meta })).reverse(), ...saved],
      running: (mine.find((job) => job.meta.status === "running") || { meta: { id: null } }).meta.id,
      queued: mine.filter((job) => job.meta.status === "queued").map((job) => job.meta.id),
    };
  }

  function jobApi(job, action, method, path, body) {
    if (action === "cancel" && method === "POST") {
      if (active(job)) endJob(job, "cancelled");
      return { cancelled: job.meta.id };
    }
    if (!action && method === "DELETE") {
      if (active(job)) endJob(job, "cancelled");
      jobs.splice(jobs.indexOf(job), 1);
      return { deleted: job.meta.id };
    }
    if (!action) return { ...job.meta };
    if (action === "log") {
      const offset = Number(new URLSearchParams(path.split("?")[1]).get("offset")) || 0;
      return { text: job.log.slice(offset), offset: job.log.length, status: job.meta.status };
    }
    if (action === "label" && method === "POST") {
      for (const key of ["name", "memo"]) if (body[key] !== undefined) job.meta[key] = body[key].trim();
      return { ...job.meta };
    }
    if (["values", "report", "build"].includes(action) && job.result && job.result[action]) return job.result[action];
    throw new Error("この結果にはありません");
  }

  window.addEventListener("beforeunload", (event) => {
    if (jobs.some(active)) event.preventDefault();   // 計算の途中で閉じると消えるので、ブラウザに確かめさせる
  });

  window.ResoSimBackend = {
    autoWorkers, cores,
    async api(path, options = {}) {
      const method = options.method || "GET";
      if (method === "POST" && /^\/api\/(jobs|modules\/values|imprints\/values)$/.test(path)) return addJob(await call(path, options));
      if (method === "GET" && path === "/api/jobs") return jobList();
      const [, id, action] = path.match(/^\/api\/jobs\/([^/?]+)(?:\/([a-z]+))?/) || [];
      const job = jobs.find((j) => j.meta.id === id);
      return job ? jobApi(job, action, method, path, options.body) : call(path, options);
    },
  };
})();
