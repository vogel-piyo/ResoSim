// 公開前の確かめ（Node）: build_web.py の出力を読み、ブラウザと同じ組み立てで API が動くこと、
// Rust（WASM）の戦闘が Python の戦闘とビット単位で同じことを、すべてのプリセットの出発点で確かめる。
//
//     node web/verify.mjs dist/web

import { readFile, readdir } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const root = resolve(process.argv[2] || "dist/web");
const load = (name) => import(pathToFileURL(join(root, name)).href);
// Pyodide は Node の Buffer を受け取れないので、Uint8Array にして渡す
const bytes = async (name) => new Uint8Array(await readFile(join(root, name)));
const pyodideDir = (await readdir(root)).find((name) => name.startsWith("pyodide-"));
const { boot } = await load("runtime.mjs");
const { loadPyodide } = await load(`${pyodideDir}/pyodide.mjs`);
const { pyodide, backend } = await boot({
  loadPyodide, indexURL: join(root, pyodideDir) + "/",
  app: await bytes("app.zip"), wasm: await bytes("resosim.wasm"),
});

function api(method, path, body) {
  const result = JSON.parse(backend.handle(method, path, body ? JSON.stringify(body) : null));
  if (result.status >= 400) throw new Error(`${method} ${path}: ${result.data.error}`);
  return result;
}

const compare = pyodide.runPython(`
import json
def compare(text, seeds):
    from native_sim import runner
    from optimizer.evaluator import run_seeds_python
    from webapp.builds import spec_from_json
    spec = spec_from_json(json.loads(text))
    native = runner.run_seeds_native(spec, range(seeds))
    if native is None:
        return f"Rust が扱えない: {runner.last_unsupported}"
    python = run_seeds_python(spec, range(seeds))
    return "" if native == python else f"値が違う: {native} / {python}"
compare
`);

const failures = [];
const options = api("GET", "/api/options").data;
for (const { name } of options.presets) {
  const { spec } = api("GET", `/api/build/preset?name=${name}`).data;
  api("GET", `/api/build/catalog?template=${spec.template}`);
  if (!api("POST", "/api/build/evaluate", { spec }).data.ok) failures.push(`${name}: 組めない`);
  const problem = compare(JSON.stringify(spec), 4);
  if (problem) failures.push(`${name}: ${problem}`);
  const started = performance.now();
  const sim = api("POST", "/api/build/simulate", { spec, runs: 64 }).data;
  console.log(`${name}: ${(sim.mean / 1e6).toFixed(2)}M（64本 ${((performance.now() - started) / 1000).toFixed(2)}秒）${problem}`);
  api("POST", "/api/build/timeline", { spec, seed: 0 });
  const saved = api("POST", "/api/builds", { name, spec });
  if (Object.keys(saved.files).length !== 1) failures.push(`${name}: 保存したファイルが返らない`);
}
// 価値表のジョブ（ブラウザでは別の Web Worker で回す）が最後まで通るか
{
  const { spec } = api("GET", `/api/build/preset?name=${options.presets[0].name}`).data;
  const { run } = api("POST", "/api/imprints/values", { spec, runs: 16 }).data;
  const started = performance.now();
  pyodide.setStdout({ batched: () => {} });
  const done = JSON.parse(pyodide.pyimport("webapp.web_backend").run_job(JSON.stringify(run)));
  if (!done.ok || !done.values.adds.length) failures.push("映痕の価値表が作れない");
  console.log(`映痕の価値表（16本）: ${((performance.now() - started) / 1000).toFixed(1)}秒`);
}
// 最適化のジョブも最後まで通るか（一番軽いブロックだけ・動作確認の本数）
for (const { name, scope } of options.presets) {
  const { condition } = JSON.parse(pyodide.runPython(`
import json
from webapp import service
lambda name: json.dumps({"condition": service.preset_condition(name)})
`)(name));
  const { run } = api("POST", "/api/jobs", {
    ...condition, scope, start_preset: name, blocks: ["consumables"], quick: true, ranking: false,
  }).data;
  const started = performance.now();
  const lines = [];
  pyodide.setStdout({ batched: (text) => lines.push(text) });
  const done = JSON.parse(pyodide.pyimport("webapp.web_backend").run_job(JSON.stringify(run)));
  if (!done.ok || !done.build.diff) failures.push(`${name}: 最適化が終わらない\n${lines.slice(-5).join("\n")}`);
  console.log(`${name}: 最適化（料理と薬だけ） ${((performance.now() - started) / 1000).toFixed(1)}秒`);
}
if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("OK");
