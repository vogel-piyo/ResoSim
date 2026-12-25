// Web 版の計算の部分: Rust の戦闘（WASM）と、Pyodide の中の Python（src/ResoSim）を組み立てる。
// ブラウザの Worker（worker.mjs）と、公開前の確かめ（verify.mjs。Node）の両方が使う。

export class Combat {
  constructor(module) {
    this.module = module;
    this.instance = null;
    this.onRun = () => {};   // 1回の呼び出しで回す本数を知らせる先（進み具合）
  }

  // ビルドの JSON・seed の並びの JSON・指定の JSON を渡し、[戻り値, 文字列] を返す（native_sim/runner.py の use_backend）
  run(build, seeds, options) {
    this.instance ??= new WebAssembly.Instance(this.module, {});
    const x = this.instance.exports;
    const allocated = [];
    const alloc = (size) => {
      const ptr = x.resosim_alloc(size) >>> 0;
      if (!ptr) throw new Error("メモリを確保できません");
      allocated.push([ptr, size]);
      return ptr;
    };
    // memory.buffer は確保のたびに変わりうるので、使う直前に読む
    const put = (bytes) => {
      const ptr = alloc(bytes.byteLength);
      new Uint8Array(x.memory.buffer).set(new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength), ptr);
      return [ptr, bytes.byteLength];
    };
    const read = (ptr, size) => new TextDecoder().decode(new Uint8Array(x.memory.buffer, ptr, size));
    try {
      const encoder = new TextEncoder();
      const seedList = BigUint64Array.from(JSON.parse(seeds), BigInt);
      this.onRun(seedList.length);
      const [buildPtr, buildLen] = put(encoder.encode(build));
      const [seedPtr] = put(seedList);
      const [optPtr, optLen] = put(encoder.encode(options));
      const errCap = 4096;
      const outPtr = alloc(8);   // 結果の場所と長さ（どちらも u32）
      const errPtr = alloc(errCap);
      const code = x.resosim_run_ex(
        buildPtr, buildLen, seedPtr, seedList.length, optPtr, optLen, outPtr, outPtr + 4, errPtr, errCap);
      let text;
      if (code === 0) {
        const [ptr, len] = new Uint32Array(x.memory.buffer, outPtr, 2);
        text = read(ptr, len);
        x.resosim_free(ptr, len);
      } else {
        text = read(errPtr, errCap).split("\0")[0];
      }
      for (const [ptr, size] of allocated) x.resosim_dealloc(ptr, size);
      return [code, text];
    } catch (error) {
      // WASM では Rust の panic を捕まえられず、止まった後の状態は信用できないので、次は新しく作り直す
      this.instance = null;
      return [2, `Rust の戦闘が止まりました: ${error.message}`];
    }
  }
}

// Pyodide に src/ResoSim と WASM を入れて、Python の受け口（webapp/web_backend.py の WebBackend）を返す
export async function boot({ loadPyodide, indexURL, app, wasm, onStage = () => {} }) {
  onStage("Python を読み込んでいます");
  const [pyodide, module] = await Promise.all([loadPyodide({ indexURL }), WebAssembly.compile(wasm)]);
  onStage("ResoSim を準備しています");
  const combat = new Combat(module);
  pyodide.unpackArchive(app, "zip", { extractDir: "/app" });
  pyodide.registerJsModule("resosim_wasm", { run: (...args) => combat.run(...args) });
  const backend = pyodide.runPython(`
import os, sys
os.environ["RESOSIM_DATA_DIR"] = "/data"
sys.path.insert(0, "/app")
import resosim_wasm
from native_sim import runner
runner.use_backend(resosim_wasm.run)
from webapp.web_backend import WebBackend
WebBackend()
`);
  return { pyodide, backend, combat };
}
