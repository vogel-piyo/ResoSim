"use strict";
// ResoSim GUI（MVP）。サーバーの API（webapp/server.py。Web 版は webapp/web_backend.py）を呼ぶだけで、計算はしない。

const $ = (id) => document.getElementById(id);
const STATUS_LABELS = {
  queued: "待ち", running: "実行中", succeeded: "完了", failed: "失敗", cancelled: "中止", interrupted: "中断（サーバーが終了した）",
};
const state = { options: null, jobs: [], current: null, logOffset: 0, logText: "", timer: null };

// Web 版（サーバーが無い）か。呼び出しは web/backend.js が Web Worker へ渡す
const WEB = Boolean(document.documentElement.dataset.web);

async function api(path, options = {}) {
  if (window.ResoSimBackend) return window.ResoSimBackend.api(path, options);
  const init = { ...options, headers: { ...(options.headers || {}) } };
  if (init.method && init.method !== "GET") init.headers["X-ResoSim"] = "1";
  if (init.body && typeof init.body !== "string") {
    init.body = JSON.stringify(init.body);
    init.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, init);
  const type = response.headers.get("Content-Type") || "";
  const data = type.includes("json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error((data && data.error) || `HTTP ${response.status}`);
  return data;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value === false || value === null || value === undefined) continue;   // 真偽の属性（disabled など）
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children) node.append(child);
  return node;
}

// イマジンの選択肢をレア度（特殊金・金・イベント・紫）ごとの見出しに分ける。
// items は {rarity, ...}、toOption は1つを option にする関数
const RARITY_GROUPS = [["humanoid", "特殊金"], ["gold", "金"], ["event", "イベント"], ["purple", "紫"]];
function imagineGroups(items, toOption) {
  const known = new Set(RARITY_GROUPS.map(([name]) => name));
  return [...RARITY_GROUPS.map(([name, label]) => [label, items.filter((i) => i.rarity === name)]),
    ["その他", items.filter((i) => !known.has(i.rarity))]]
    .filter(([, group]) => group.length)
    .map(([label, group]) => el("optgroup", { label }, ...group.map(toOption)));
}

// ドラッグで動かす。handle を押して少し動かすと始まり、離した所で onDrop(行き先) を呼ぶ（Esc でやめる）。
// find(x, y) は指している行き先（無ければ null）、show(行き先) はその印（終わりは null）。
// 画面の上下の端ではスクロールする。HTML のドラッグと違いタッチでも動く
function makeDraggable(handle, { find, show, onDrop, onStart = () => {}, onEnd = () => {} }) {
  handle.classList.add("drag-handle");
  handle.addEventListener("pointerdown", (down) => {
    if (down.button !== 0) return;
    down.preventDefault();
    handle.setPointerCapture(down.pointerId);
    let active = false, x = down.clientX, y = down.clientY, frame = null;
    const update = () => show(find(x, y));
    const scroll = () => {
      const edge = 60;
      // 端の近くでつかんだだけでは動かさない（端の方へ動かしたときだけ）
      const by = y < edge && y < down.clientY ? y - edge
        : y > innerHeight - edge && y > down.clientY ? y - (innerHeight - edge) : 0;
      if (by) { window.scrollBy(0, by / 4); update(); }
      frame = requestAnimationFrame(scroll);
    };
    const move = (e) => {
      x = e.clientX; y = e.clientY;
      if (!active) {
        if (Math.hypot(x - down.clientX, y - down.clientY) < 5) return;
        active = true;
        document.body.classList.add("dragging");
        onStart();
        frame = requestAnimationFrame(scroll);
      }
      update();
    };
    const finish = (drop) => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", cancel);
      handle.removeEventListener("lostpointercapture", cancel);
      document.removeEventListener("keydown", key, true);
      cancelAnimationFrame(frame);
      if (!active) return;
      document.body.classList.remove("dragging");
      const target = drop ? find(x, y) : null;
      show(null);
      onEnd();
      if (target !== null) onDrop(target);
    };
    const up = (e) => { x = e.clientX; y = e.clientY; finish(true); };
    const cancel = () => finish(false);
    const key = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); } };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", cancel);
    handle.addEventListener("lostpointercapture", cancel);
    document.addEventListener("keydown", key, true);
  });
}

// 通知: エラーは閉じるまで残し、それ以外は数秒で消す（画面の右下。どこまでスクロールしていても見える）
function notify(text, isError = false) {
  const box = $("toasts");
  if (!box || !text) return;
  const close = () => item.remove();
  const item = el("div", { class: `toast ${isError ? "error" : ""}`, role: isError ? "alert" : "status" },
    el("span", { class: "toast-text" }, text), el("button", { title: "閉じる", onclick: close }, "×"));
  box.append(item);
  while (box.children.length > 4) box.firstChild.remove();
  if (!isError) setTimeout(close, 4000);
}

function fmtTime(seconds) {
  if (!seconds) return "";
  const d = new Date(seconds * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// ジョブを計算した版。今の版と違えば（記録の無い以前のジョブも）、値が今と違いうることを oldVersionNote で出す
const versionText = (job) => (job.version ? `v${job.version} で計算` : "版の記録なし");
const isOldVersion = (job) => job.status === "succeeded" && job.version !== state.options.version;
function oldVersionNote(job) {
  if (!isOldVersion(job)) return "";
  return el("div", { class: "old-version" }, job.version
    ? `v${job.version} で計算した結果です。今の版（v${state.options.version}）で測ると、数値が違うことがあります。`
    : `計算した版の記録が無い結果です。今の版（v${state.options.version}）で測ると、数値が違うことがあります。`);
}

function fmtDuration(seconds) {
  const m = Math.floor(seconds / 60), s = Math.floor(seconds % 60);
  return m ? `${m}分${s}秒` : `${s}秒`;
}

// ---- 戦闘の条件（ビルド画面と最適化の画面で共通。optimizer/battle.py） ------------
// value は {duration, target, rank, season_strength, past_season, max_hp, count, mortal, decline, <スキル>_targets, hp_wave, adaptability, dummy_hp_wave, dummy_adaptability, unity, vow, vow_level}。
// rank は敵の種別（normal ノーマル / elite 精鋭 / boss ボス）。以前の elite（1/0）が残っていればボス／ノーマルと読む。
// 空の項目はテンプレートの既定。onchange は新しい値を受け取る（呼んだ側が描き直す）。
// 以前は味方のバフの欄にあった戦闘の状況（実戦・かかし）を、戦闘の条件へ移した {allies, battle}（optimizer/battle.py の move_conditions と同じ）
function moveBattleConditions(allies, battle) {
  const defaults = { dummy_attacking: { hp_wave: 1, adaptability: 0 }, real_combat: { hp_wave: 1, adaptability: 0.5 } };
  const isCondition = (a) => a.split(":")[0] in defaults;
  const found = allies.filter(isCondition).map((a) => {
    const [name, ...params] = a.split(":");
    return { ...defaults[name], ...Object.fromEntries(params.map((p) => p.split("=")).map(([k, x]) => [k, Number(x)])) };
  });
  if (!found.length) return { allies, battle };
  const next = { ...(battle || {}) };
  if (next.target === "dummy_attacking") next.target = "dummy";
  const prefix = next.target === "enemy" ? "" : "dummy_";
  next[`${prefix}hp_wave`] = Math.max(...found.map((c) => c.hp_wave));
  next[`${prefix}adaptability`] = found.reduce((product, c) => product * c.adaptability, 1);
  return { allies: allies.filter((a) => !isCondition(a)), battle: next };
}

function battleEditor(value, onchange, { options, defaultDuration, templateTargetLabel, usesSeasonStrength, startLabel, startResources, reachSkills }) {
  const v = { ...(value || {}) };
  // 以前の対象「攻撃してくるかかし1体」は、かかし1体の割合の設定として読む
  if (v.target === "dummy_attacking") Object.assign(v, { target: "dummy", dummy_hp_wave: 1, dummy_adaptability: 0 });
  const set = (changes) => {
    const next = { ...v, ...changes };
    for (const [k, x] of Object.entries(next)) if (x === null || x === "" || x === undefined) delete next[k];
    onchange(next);
  };
  const kind = v.target || "template";
  const d = options.enemy_defaults;
  const get = (key) => (v[key] ?? d[key]);
  const num = (key, attrs = {}, scale = 1) => el("input", {
    type: "number", value: v[key] === undefined ? "" : String(+(v[key] * scale).toFixed(6)),
    placeholder: d[key] === undefined ? "" : String(d[key] * scale),
    onchange: (e) => set({ [key]: e.target.value === "" ? null : Number(e.target.value) / scale }), ...attrs,
  });
  const row = (label, control, note) => el("label", { class: "row" }, el("span", {}, label), control,
    note ? el("span", { class: "note" }, note) : "");
  const box = el("div", { class: "battle-editor" });
  box.append(row("戦闘時間（秒）", el("input", {
    type: "number", min: "1", max: String(options.max_duration), value: v.duration ?? "",
    placeholder: defaultDuration ? `${defaultDuration}（既定）` : "打ち切りなし",
    onchange: (e) => set({ duration: e.target.value === "" ? null : Number(e.target.value) }),
  })));
  const target = el("select", { onchange: (e) => set({ target: e.target.value === "template" ? null : e.target.value,
    ...Object.fromEntries((reachSkills || []).map((s) => [s.key, null])) }) },
    ...options.targets.map((t) => {
      // テンプレートの既定は、その中身（対象のモデルなし・かかし1体など）を名前にする
      let label = t.name === "template" ? (templateTargetLabel || t.label) : t.label;
      // 中身がほかの選択肢と同じ名前（かかし1体）なら、どちらか分かるように既定と書く
      if (t.name === "template" && options.targets.some((o) => o.name !== "template" && o.label === label)) label += "（既定）";
      const o = el("option", { value: t.name }, label);
      if (t.name === kind) o.selected = true;
      return o;
    }));
  box.append(row("対象", target));
  if (kind === "enemy") {
    const current = v.rank || (v.elite === undefined ? options.default_rank : (v.elite ? "boss" : "normal"));
    const rank = el("select", { onchange: (e) => set({ rank: e.target.value, elite: null }) },
      ...(options.ranks || []).map((r) => { const o = el("option", { value: r.name }, r.label); if (r.name === current) o.selected = true; return o; }));
    box.append(row("敵の種別", rank, "「精鋭以上へ」（精鋭打撃・焚攻・料理）は精鋭とボス、装備の「対ボスダメージ」はボスにだけ乗る"));
    // HPが時間で減るときは、最大HPも撃破も使わない
    const decline = el("input", { type: "checkbox", onchange: (e) => set({ decline: e.target.checked ? 1 : null, mortal: null }) });
    decline.checked = !!v.decline;
    box.append(el("label", { class: "check" }, decline, "HPが時間で減る（戦闘時間をかけて100%→0%）"));
    if (!v.decline) box.append(row("最大HP（1体）", num("max_hp", { min: "1", step: "any" })));
    const count = el("select", { onchange: (e) => set({ count: Number(e.target.value) }) },
      ...Array.from({ length: 20 }, (_, i) => i + 1).map((n) => { const o = el("option", { value: n }, `${n}体`); if (n === get("count")) o.selected = true; return o; }));
    box.append(row("敵の数", count));
    const mortal = el("input", { type: "checkbox", onchange: (e) => set({ mortal: e.target.checked ? 1 : null }) });
    mortal.checked = !!v.mortal;
    if (!v.decline) box.append(el("label", { class: "check" }, mortal, "HPが0になった敵は撃破される"));
    if (usesSeasonStrength) {
      box.append(row("祈り強度", num("season_strength", { min: "0", step: "1" }), "0 なら強度の差による増減なし"));
      const past = el("input", { type: "checkbox", onchange: (e) => set({ past_season: e.target.checked ? 1 : 0 }) });
      past.checked = !!get("past_season");
      box.append(el("label", { class: "check" }, past, "過去のシーズンの敵（与ダメージ+100%）"));
    }
    box.append(el("p", { class: "note" }, (v.decline
      ? "どの敵のHPも戦闘時間に合わせて同じ割合で減り、与えたダメージでは減りません。どのビルドも同じ減り方で比べるので、最適化に向きます。"
      : v.mortal
      ? "撃破された敵には以後当たりません。全滅した後は戦闘時間の終わりまでダメージが入らないので、合計ダメージは敵のHPの合計あたりで頭打ちになります。"
      : "敵は撃破されません（HPは0で止まり、ダメージは入り続ける）。")));
  } else if (kind !== "template") {
    box.append(el("p", { class: "note" }, "かかしは祈り強度によるダメージの増減がありません。"
      + (kind === "dummies5" ? "かかし5体はノーマルです（精鋭打撃・焚攻・料理の「精鋭以上へ」も「対ボスダメージ」も乗らない）。" : "かかし1体は精鋭です（「対ボスダメージ」は乗らない）。")));
  }
  // モジュールの極・HP変動と極・適応力。既定が違うので、敵とそれ以外で別の項目に持つ
  const prefix = kind === "enemy" ? "" : "dummy_";
  const percent = (key) => num(prefix + key, { min: "0", max: "100", step: "any",
    placeholder: String(options.uptime_defaults[prefix + key] * 100) }, 100);
  box.append(
    row("極・HP変動を補う割合（%）", percent("hp_wave"), "被弾や味方の回復で付く分。自分のHPの払い・回復で付いている間は、この値に関係なく付く"),
    row("極・適応力の稼働率（%）", percent("adaptability"), "維持できるなら 100、攻撃を受け続けるなら 0"));
  // 届く範囲の狭いスキルの当たる数（配置で変わる。敵は敵の数まで。reachSkills はそのジョブのもの）
  const reach = (reachSkills || []).map((s) => (
    { ...s, limit: kind === "enemy" ? Math.min(s.max[kind], get("count")) : s.max[kind] || 0 })).filter((s) => s.limit > 1);
  for (const s of reach) {
    const current = Math.min(v[s.key] || s.default, s.limit);
    box.append(row(`${s.label}の当たる数`, el("select", { onchange: (e) => set({ [s.key]: Number(e.target.value) }) },
      ...Array.from({ length: s.limit }, (_, i) => i + 1).map((n) => {
        const o = el("option", { value: n }, `${n}体まで${n === s.default ? "（既定）" : ""}`);
        if (n === current) o.selected = true;
        return o;
      }))));
  }
  if (reach.length) box.append(el("p", { class: "note" }, "当たる数は敵の密集のしかたで変わります。理想的に集まっていれば全員に当たります。"));
  // 極限空間の効果（団結の力・誓約の儀）。選ばなければ含めない
  const unity = el("input", { type: "checkbox", onchange: (e) => set({ unity: e.target.checked ? 1 : null }) });
  unity.checked = !!v.unity;
  box.append(el("label", { class: "check" }, unity, `団結の力を含める（与ダメージ+${+(options.unity_up * 100).toFixed(2)}%。ほかの効果とは別に掛かる）`));
  const vow = options.vow;
  const vowStat = el("select", { onchange: (e) => set(e.target.value
    ? { vow: e.target.value, vow_level: v.vow_level || vow.default_level } : { vow: null, vow_level: null }) },
    el("option", { value: "" }, "含めない"),
    ...vow.stats.map((s) => { const o = el("option", { value: s.name }, s.label); if (s.name === v.vow) o.selected = true; return o; }));
  box.append(row("誓約の儀", vowStat));
  if (v.vow) {
    const level = v.vow_level || vow.default_level;
    box.append(row("誓約レベル", el("select", { onchange: (e) => set({ vow_level: Number(e.target.value) }) },
      ...Array.from({ length: vow.max_level }, (_, i) => i + 1).map((n) => {
        const o = el("option", { value: n }, `Lv${n}（+${+(n * vow.per_level * 100).toFixed(2)}%）`);
        if (n === level) o.selected = true;
        return o;
      }))));
  }
  // 開始状態（リソースの上限に対する割合。炎魂・双炎ランクは個数・段）。空欄はテンプレートの開始状態のまま。
  // 出すのはそのジョブのものだけ（startResources。炎舞ゲージは炎舞、双炎ランクは双炎型）
  box.append(el("p", { class: "note" }, `開始状態（空欄はテンプレートの既定: ${startLabel || "既定の値"}）`));
  for (const r of startResources || options.start_resources || []) {
    const count = r.count;
    const rank = r.name === "formless_rank";
    const unit = rank ? "（0〜6。6=S）" : count ? "（個）" : "（%）";
    box.append(row(`${r.label}${unit}`,
      num(`start_${r.name}`, { min: "0", max: String(count || 100), step: count ? "1" : "any" }, count || 100),
      rank ? "付いてから10秒で消える（最初の特殊攻撃・マスタリースキルで1段上がる）" : ""));
  }
  return box;
}

// ---- 最適化の条件（保存した条件・プリセットの値。webapp/conditions.py） ------------------
// 条件はプリセットに依存しない: どのジョブ・シーズンの条件か（scope）と、すべての値を持つ。
// プリセットを選ぶのはその値をフォームに写すため（写した後はプリセットを見ない。出発点は①で別に選ぶ）。
// 選んだ条件をフォームに写し、フォームがそのまま条件の編集画面になる。保存はフォームから読んだもの。
// キーは "preset:<名前>"（プリセットの値）か "cond:<id>"（保存した条件）。

function presetInfo(name) {
  return state.options.presets.find((p) => p.name === name);
}

function scopeInfo(scope) {
  return state.options.scopes.find((s) => s.scope === scope);
}

// 今の条件のジョブ・シーズンの情報（イマジンの候補・心相投影・戦闘の既定）。
// プリセットの値を写したときは、出発点のイマジン（start_imagines）もそのプリセットのもの
function currentScope() {
  const c = state.cond;
  if (!c) return null;
  const preset = c.preset && presetInfo(c.preset);
  return { start_imagines: [], ...scopeInfo(c.scope), ...(preset ? { start_imagines: preset.start_imagines } : {}) };
}

function savedCondition(id) {
  return (state.conditions || []).find((c) => c.id === id);
}

// 条件のキー → {key, scope, preset, id, name, condition}（無ければ null）
function resolveCondition(key) {
  if (!key) return null;
  if (key.startsWith("cond:")) {
    const saved = savedCondition(key.slice(5));
    if (!saved || !scopeInfo(saved.condition.scope)) return null;
    return { key, scope: saved.condition.scope, preset: null, id: saved.id, name: saved.name, condition: saved.condition };
  }
  const name = key.startsWith("preset:") ? key.slice(7) : key;
  const preset = presetInfo(name);
  return preset
    ? { key: `preset:${name}`, scope: preset.scope, preset: name, id: null, name: null, condition: preset.condition }
    : null;
}

// 条件の名前（ジョブの一覧や比較の表示に使う）
function conditionLabel(key) {
  const c = resolveCondition(key);
  if (!c) return key && key.startsWith("cond:") ? "削除した条件" : (key || "").replace(/^preset:/, "");
  return c.id ? c.name : `プリセット ${c.preset} の値`;
}

function fillConditions() {
  const select = $("condition");
  const current = state.cond && state.cond.key;
  select.replaceChildren();
  const saved = el("optgroup", { label: "保存した条件" });
  for (const c of state.conditions || []) {
    const scope = scopeInfo(c.condition.scope);
    if (!scope) continue;   // 今は無いジョブ・シーズンの条件（S3 など）
    saved.append(el("option", { value: `cond:${c.id}` }, `${c.name}（${scope.label}）`));
  }
  if (saved.children.length) select.append(saved);
  const presets = el("optgroup", { label: "プリセットの値を写す" });
  for (const p of state.options.presets) {
    presets.append(el("option", { value: `preset:${p.name}` }, p.name));
  }
  select.append(presets);
  if (current && [...select.options].some((o) => o.value === current)) select.value = current;
}

// 条件を選ぶ（フォームに写す）。force でなければ、編集中の変更を捨ててよいか確かめる
function selectCondition(key, { force = false } = {}) {
  const next = resolveCondition(key);
  if (!next) return false;
  if (!force && state.cond && state.cond.key !== next.key && conditionDirty()
      && !confirm("最適化の条件に保存していない変更があります。別の条件を選ぶと変更は消えます。続けますか？")) {
    $("condition").value = state.cond.key;
    return false;
  }
  const scope = scopeInfo(next.scope);
  state.cond = next;
  fillConditions();
  $("condition").value = next.key;
  applyCondition(next.condition, currentScope());
  $("cond-name").value = next.id ? next.name : "";
  state.condClean = conditionSnapshot();
  updateConditionState();
  return true;
}

function applyCondition(c, scope) {
  const preset = state.cond.preset && presetInfo(state.cond.preset);
  $("preset-note").textContent = `ジョブ・シーズン: ${scope.label}`
    + (preset ? `／プリセット ${preset.name}（${preset.description}）の値を写しています。保存した条件はプリセットを変えても変わりません` : "");
  fillLevels(c.levels || {}, scope);
  fillImagineConditions(c, scope);
  fillGemConditions(c);
  $("keep-gear").checked = !!c.keep_gear;
  $("no-auto-assist").checked = !!c.no_auto_assist;
  // 戦闘の条件を書いていない条件では移す先が無いので、状況は味方のバフに残す（一覧の下に名前で出て、消せる）
  const moved = c.battle ? moveBattleConditions(c.allies || [], c.battle) : { allies: c.allies || [], battle: null };
  state.allies = [...moved.allies];
  renderAllies();
  $("battle-override").checked = Boolean(moved.battle);
  state.battle = moved.battle ? { ...moved.battle } : null;
  renderBattle();
  const pattern = $("pattern");
  const previous = pattern.value;
  pattern.replaceChildren(el("option", { value: "" }, "出発点のまま"),
    ...scope.patterns.map((p) => el("option", { value: p.id }, p.display_name)));
  if ([...pattern.options].some((o) => o.value === previous)) pattern.value = previous;
  fillStartJobs();
}

function fillLevels(levels, scope) {
  const choices = (state.options.equipment_levels || {})[scope.season] || {};
  const kinds = state.options.equipment_kinds;
  $("levels-box").replaceChildren(...Object.entries(choices).map(([kind, list]) => {
    const value = levels[kind];
    const options = list.map((c) => c.level);
    if (value && !options.includes(value)) options.push(value);
    const select = el("select", { "data-kind": kind },
      el("option", { value: "" }, "候補にしない"),
      ...options.sort((a, b) => a - b).map((lv) => {
        const info = list.find((c) => c.level === lv);
        const past = info && info.season !== scope.season ? `（${info.season.toUpperCase()}）` : "";
        return el("option", { value: lv }, `${lv}${past}`);
      }));
    select.value = value ? String(value) : "";
    return el("label", { class: "row" }, el("span", {}, kinds[kind] || kind), select);
  }));
}

function fillGemConditions(c) {
  $("gem-grade").replaceChildren(...state.options.gem_grades.map((g) => el("option", { value: g.name }, g.label)));
  $("gem-grade").value = c.gem_grade || "kiwami";
  const rarities = c.gem_rarities || state.options.gem_rarities.map((r) => r.name);
  $("gem-rarities").replaceChildren(...state.options.gem_rarities.map((r) => {
    const box = el("input", { type: "checkbox", value: r.name });
    box.checked = rarities.includes(r.name);
    return el("label", { class: "check" }, box, r.label);
  }));
}

const RARITY_ORDER = () => state.options.rarities.map((r) => r.name);

const imagineOption = (i) => el("option", { value: i.name }, i.display_name);

function fillImagineConditions(c, preset) {  // preset: currentScope()
  const rarities = c.imagine_slots ? [...new Set(c.imagine_slots)] : (c.imagine_rarities || RARITY_ORDER());
  $("imagine-rarities").replaceChildren(...state.options.rarities.filter((r) =>
    preset.imagines.some((i) => i.rarity === r.name)).map((r) => {
    const count = preset.imagines.filter((i) => i.rarity === r.name).length;
    const box = el("input", { type: "checkbox", value: r.name });
    box.checked = rarities.includes(r.name);
    return el("label", { class: "check" }, box, `${r.label}（${count}）`);
  }));
  const names = RARITY_ORDER().filter((n) => preset.imagines.some((i) => i.rarity === n));
  const label = (n) => state.options.rarities.find((r) => r.name === n).label;
  const pairs = [];
  names.forEach((a, i) => names.slice(i).forEach((b) => pairs.push([a, b])));
  const slots = $("imagine-slots");
  slots.replaceChildren(el("option", { value: "" }, "指定しない"),
    ...pairs.map(([a, b]) => el("option", { value: `${a},${b}` }, `${label(a)}・${label(b)}`)));
  slots.value = c.imagine_slots ? [...c.imagine_slots].sort((x, y) => names.indexOf(x) - names.indexOf(y)).join(",") : "";
  $("imagine-refine-all").replaceChildren(...[5, 4, 3, 2, 1, 0].map((n) =>
    el("option", { value: n }, n === 5 ? "すべて5凸（既定）" : `すべて${n}凸`)));
  $("imagine-refine-all").value = String(c.imagine_refine_all ?? 5);
  $("imagine-refines").replaceChildren(...Object.entries(c.imagine_refines || {}).map(([n, v]) => refineItem(preset, n, v)));
  $("imagine-excluded").replaceChildren(...(c.imagine_excluded || []).map((n) => excludeItem(preset, n)));
  for (const id of ["imagine1", "imagine2"]) {
    $(id).replaceChildren(...imagineGroups(preset.imagines, imagineOption));
  }
  const fixed = c.imagines && c.imagines.length === 2 ? c.imagines : null;
  $("imagine1").value = fixed ? fixed[0] : (preset.start_imagines[0] || preset.imagines[0].name);
  $("imagine2").value = fixed ? fixed[1] : (preset.start_imagines[1] || preset.imagines[1].name);
  $("fix-imagines").checked = Boolean(fixed);
  $("imagine-pick").classList.toggle("hidden", !fixed);
  updateImagineConditions();
}

function updateImagineConditions() {
  const fixed = $("fix-imagines").checked;
  $("imagine-conditions").classList.toggle("hidden", fixed);
  const slotted = !!$("imagine-slots").value;
  $("imagine-rarities").querySelectorAll("input").forEach((box) => { box.disabled = slotted; });
}

// 個別の凸の1行（イマジン・凸・消すボタン）
function refineItem(preset, name, value) {
  const imagine = el("select", { class: "refine-name" }, ...imagineGroups(preset.imagines, imagineOption));
  if (!preset.imagines.some((i) => i.name === name)) imagine.append(el("option", { value: name }, name));
  imagine.value = name;
  const refine = el("select", { class: "refine-value" },
    ...[5, 4, 3, 2, 1, 0].map((n) => el("option", { value: n }, `${n}凸`)));
  refine.value = String(value);
  const item = el("div", { class: "refine-item" }, imagine, refine,
    el("button", { type: "button", class: "mini danger", title: "この凸の指定を消す", onclick: () => {
      item.remove();
      updateConditionState();
    } }, "×"));
  return item;
}

// 候補に含めないイマジンの1行（イマジン・消すボタン）
function excludeItem(preset, name) {
  const imagine = el("select", { class: "exclude-name", onchange: () => updateConditionState() },
    ...imagineGroups(preset.imagines, imagineOption));
  if (!preset.imagines.some((i) => i.name === name)) imagine.append(el("option", { value: name }, name));
  imagine.value = name;
  const item = el("div", { class: "refine-item" }, imagine,
    el("button", { type: "button", class: "mini danger", title: "候補に戻す", onclick: () => {
      item.remove();
      updateConditionState();
    } }, "×"));
  return item;
}

function addExcludeItem() {
  const preset = currentScope();
  const used = new Set(readExcluded());
  // 出発点で装備していないものから先に（装備しているものを外すことは少ないので）
  const start = new Set(preset.start_imagines || []);
  const next = preset.imagines.find((i) => !used.has(i.name) && !start.has(i.name))
    || preset.imagines.find((i) => !used.has(i.name));
  if (!next) return;
  $("imagine-excluded").append(excludeItem(preset, next.name));
  updateConditionState();
}

function readExcluded() {
  return [...new Set([...$("imagine-excluded").querySelectorAll(".exclude-name")].map((s) => s.value))];
}

function addRefineItem() {
  const preset = currentScope();
  const used = new Set([...$("imagine-refines").querySelectorAll(".refine-name")].map((s) => s.value));
  // 出発点で装備しているイマジンから先に
  const order = [...(preset.start_imagines || []).map((n) => preset.imagines.find((i) => i.name === n)).filter(Boolean),
    ...preset.imagines];
  const next = order.find((i) => !used.has(i.name)) || preset.imagines[0];
  if (!next) return;
  $("imagine-refines").append(refineItem(preset, next.name, $("imagine-refine-all").value));
  updateConditionState();
}

function readRefines() {
  const refines = {};
  for (const item of $("imagine-refines").querySelectorAll(".refine-item")) {
    const name = item.querySelector(".refine-name").value;
    if (name in refines) {
      const label = item.querySelector(".refine-name").selectedOptions[0].textContent;
      throw new Error(`個別の凸で同じイマジンを2回指定しています（${label}）`);
    }
    refines[name] = Number(item.querySelector(".refine-value").value);
  }
  return refines;
}

// 味方のバフ（ビルドの画面の「味方のバフ・戦闘の状況」と同じ形。指定は "名前:引数=値:…"）
function renderAllies() {
  const allies = state.allies || [];
  const known = new Set(state.options.allies.map((a) => a.name));
  const write = (next) => {
    state.allies = next;
    renderAllies();
    updateConditionState();
  };
  const rows = state.options.allies.map((ally) => {
    const index = allies.findIndex((a) => a.split(":")[0] === ally.name);
    const on = index >= 0;
    const params = on ? Object.fromEntries(allies[index].split(":").slice(1).map((p) => p.split("="))) : {};
    const set = (enabled, values) => {
      const next = allies.filter((a) => a.split(":")[0] !== ally.name);
      if (enabled) {
        const extra = Object.entries(values)
          .filter(([k, v]) => v !== "" && v !== undefined && Number(v) !== ally.params[k])
          .map(([k, v]) => `${k}=${v}`);
        // 並びは今の位置のまま（付け外しで順番が変わると「変更あり」になるため）
        if (on) next.splice(index, 0, [ally.name, ...extra].join(":"));
        else next.push([ally.name, ...extra].join(":"));
      }
      write(next);
    };
    const checkbox = el("input", { type: "checkbox", onchange: (e) => set(e.target.checked, params) });
    checkbox.checked = on;
    const row = el("div", { class: "ally" }, el("label", { class: "check" }, checkbox, ally.display_name));
    if (on) {
      for (const [k, d] of Object.entries(ally.params)) {
        row.append(el("label", { class: "inline param" }, el("span", {}, k),
          el("input", { type: "number", step: "any", value: params[k] ?? d, placeholder: String(d),
            onchange: (e) => set(true, { ...params, [k]: e.target.value }) })));
      }
    }
    return row;
  });
  // 一覧に無い名前（保存した後で無くなったものなど）も消せるように出す
  for (const spec of allies.filter((a) => !known.has(a.split(":")[0]))) {
    rows.push(el("div", { class: "ally" }, el("code", {}, spec),
      el("button", { type: "button", class: "mini danger", title: "消す", onclick: () => write(allies.filter((a) => a !== spec)) }, "×")));
  }
  $("allies").replaceChildren(...rows);
}

// フォーム → 条件（保存する形。webapp/conditions.py の CONDITION_FIELDS）
function readCondition() {
  const c = { scope: state.cond.scope };
  c.levels = Object.fromEntries([...$("levels-box").querySelectorAll("select")]
    .filter((s) => s.value).map((s) => [s.dataset.kind, Number(s.value)]));
  if ($("keep-gear").checked) c.keep_gear = true;
  if ($("no-auto-assist").checked) c.no_auto_assist = true;
  c.gem_grade = $("gem-grade").value;
  c.gem_rarities = [...$("gem-rarities").querySelectorAll("input:checked")].map((b) => b.value);
  if ($("fix-imagines").checked) {
    c.imagines = [$("imagine1").value, $("imagine2").value];
  } else {
    const slots = $("imagine-slots").value;
    if (slots) c.imagine_slots = slots.split(",");
    else c.imagine_rarities = [...$("imagine-rarities").querySelectorAll("input:checked")].map((b) => b.value);
    const all = Number($("imagine-refine-all").value);
    if (all !== 5) c.imagine_refine_all = all;
    c.imagine_refines = readRefines();
    const excluded = readExcluded();
    if (excluded.length) c.imagine_excluded = excluded;
  }
  if (state.allies && state.allies.length) c.allies = [...state.allies];
  if ($("battle-override").checked) c.battle = state.battle || {};
  return c;
}

function conditionSnapshot() {
  try { return JSON.stringify(readCondition()); } catch (error) { return `!${error.message}`; }
}

function conditionDirty() {
  return Boolean(state.cond) && state.condClean !== conditionSnapshot();
}

function updateConditionState() {
  const c = state.cond;
  if (!c) return;
  const dirty = conditionDirty();
  const text = c.id
    ? `保存した条件「${c.name}」${dirty ? "・● 保存した後に変更あり" : ""}`
    : `プリセット ${c.preset} の値（まだ保存していない条件）${dirty ? "・● 変更あり" : ""}`;
  $("cond-state").textContent = text;
  $("cond-state").classList.toggle("dirty", dirty);
  $("cond-delete").disabled = !c.id;
  $("cond-save").textContent = c.id ? "上書き保存" : "保存";
}

async function refreshConditions() {
  try { state.conditions = (await api("/api/conditions")).conditions; } catch (error) { state.conditions = []; }
  if (state.options) fillConditions();
  if (window.ResoSimBuild) window.ResoSimBuild.conditionsChanged();
}

async function saveCondition(asNew) {
  let condition;
  try { condition = readCondition(); } catch (error) { notify(error.message, true); return; }
  const c = state.cond;
  const name = $("cond-name").value.trim();
  if (!name) {
    notify("条件の名前を入れてから保存してください", true);
    $("cond-name").focus();
    return;
  }
  await refreshConditions();
  let id = !asNew && c.id ? c.id : null;
  if (id) {
    const current = savedCondition(id);
    if (current && !confirm(`保存した条件「${current.name}」を上書きしますか？${current.name !== name ? `\n名前は「${name}」に変わります。` : ""}`)) return;
  } else {
    const same = (state.conditions || []).find((x) => x.name === name);
    if (same) {
      if (!asNew && confirm(`同じ名前の条件「${name}」が既にあります。上書きしますか？（キャンセルで別の条件として保存）`)) id = same.id;
    }
  }
  try {
    const saved = await api("/api/conditions", { method: "POST", body: { name, condition, id } });
    await refreshConditions();
    selectCondition(`cond:${saved.id}`, { force: true });
    notify(`最適化の条件「${name}」を保存しました`);
  } catch (error) {
    notify(`保存できませんでした: ${error.message}`, true);
  }
}

async function deleteCondition() {
  const c = state.cond;
  if (!c || !c.id) return;
  if (!confirm(`保存した条件「${c.name}」を削除しますか？（この条件を使ったジョブの結果は残ります）`)) return;
  try { await api(`/api/conditions/${c.id}`, { method: "DELETE" }); } catch (error) { notify(error.message, true); return; }
  await refreshConditions();
  const fallback = state.options.presets.find((p) => p.scope === c.scope) || state.options.presets[0];
  selectCondition(`preset:${fallback.name}`, { force: true });
  notify(`最適化の条件「${c.name}」を削除しました`);
}

// 戦闘の条件（指定したときだけ送る。指定しなければ出発点のまま）
function renderBattle() {
  const preset = currentScope();
  if (!preset) return;
  $("battle-note").textContent = "指定しなければ①のビルドの戦闘の条件のまま最適化します。";
  const on = $("battle-override").checked;
  $("battle-box").classList.toggle("hidden", !on);
  if (!on) return;
  $("battle-box").replaceChildren(battleEditor(state.battle || {}, (next) => {
    state.battle = next;
    renderBattle();
    updateConditionState();
  }, {
    options: state.options.battle, defaultDuration: preset.duration,
    templateTargetLabel: preset.template_target_label, usesSeasonStrength: preset.uses_season_strength,
    startLabel: preset.start_label, startResources: preset.start_resources, reachSkills: preset.reach_skills,
  }));
}

// 出発点のビルドの条件（キー）。分からなければ null
function startCondition(start = $("start-job").value) {
  let found = null;
  if (start.startsWith("preset:")) {
    found = start;
  } else if (start === "editor") {
    const editor = window.ResoSimBuild && window.ResoSimBuild.current();
    found = editor && (editor.condition || (editor.preset && `preset:${editor.preset}`));
  } else if (start.startsWith("build:")) {
    const build = (state.builds || []).find((b) => b.id === start.slice(6)) || {};
    found = build.condition || (build.preset && `preset:${build.preset}`);
  } else if (start) {
    const request = (state.jobs.find((j) => j.id === start) || {}).request || {};
    found = request.condition_id ? `cond:${request.condition_id}` : (request.preset && `preset:${request.preset}`);
  }
  if (found && !resolveCondition(found) && found.startsWith("cond:")) return null;
  return found || null;
}

// 出発点のビルドが別の条件で作ったものなら知らせる
function updateStartNote() {
  const from = startCondition();
  const note = $("start-note");
  const current = state.cond && state.cond.key;
  const sameScope = from && from.startsWith("preset:") && state.cond && (resolveCondition(from) || {}).scope === state.cond.scope;
  const differs = from && current && from !== current && !sameScope;
  note.classList.toggle("hidden", !differs);
  if (differs) note.textContent = `①のビルドの条件は「${conditionLabel(from)}」ですが、ここで選んでいる「${conditionLabel(current)}」を使います。`;
}

// 出発点を選んだら、条件をそのビルドの条件に合わせる（ユーザーは後から変えられる）
function syncConditionToStart() {
  const from = startCondition();
  if (!from || (state.cond && from === state.cond.key)) return;
  // プリセットの出発点は、条件のジョブ・シーズンが同じなら条件を変えない（条件はプリセットに付かない）
  const next = resolveCondition(from);
  if (from.startsWith("preset:") && next && state.cond && next.scope === state.cond.scope) return;
  selectCondition(from);
}

function fillStartJobs() {
  const select = $("start-job");
  const previous = select.value;
  const scope = state.cond && state.cond.scope;
  select.replaceChildren();
  const editor = window.ResoSimBuild && window.ResoSimBuild.current();
  if (editor) select.append(el("option", { value: "editor" }, `ビルド画面で編集中のビルド（${editor.label}）`));
  const saved = el("optgroup", { label: "保存したビルド" });
  for (const build of state.builds || []) {
    const cond = build.condition ? conditionLabel(build.condition) : build.preset;
    saved.append(el("option", { value: `build:${build.id}` }, cond ? `${build.name}（${cond}）` : build.name));
  }
  if (saved.children.length) select.append(saved);
  const results = el("optgroup", { label: "最適化の結果" });
  for (const job of state.jobs) {
    if (!job.has_result || !job.request) continue;
    const cond = job.request.condition_label || job.request.preset || job.id;
    results.append(el("option", { value: job.id },
      (job.name ? `${job.name}（${fmtTime(job.created)} の結果）` : `${fmtTime(job.created)} の結果（${cond}）`)
        + (isOldVersion(job) ? `・${versionText(job)}` : "")));
  }
  if (results.children.length) select.append(results);
  // プリセットの出発点（すべてのジョブ・シーズン。選ぶと②の条件をそのジョブ・シーズンに合わせる）
  const presets = el("optgroup", { label: "プリセットの出発点" });
  for (const p of state.options.presets) {
    presets.append(el("option", { value: `preset:${p.name}` }, `${p.name}（${p.description}）`));
  }
  if (presets.children.length) select.append(presets);
  if ([...select.options].some((o) => o.value === previous)) select.value = previous;
  else {
    // 前の出発点が無ければ、条件の値を写したプリセットの出発点か、同じジョブ・シーズンの最初のプリセット
    const own = state.cond && state.cond.preset && `preset:${state.cond.preset}`;
    const sameScope = state.options.presets.find((p) => p.scope === scope);
    const first = sameScope ? presets.querySelector(`option[value="preset:${sameScope.name}"]`) : presets.querySelector("option");
    select.value = own && [...select.options].some((o) => o.value === own) ? own : (first ? first.value : select.value);
  }
  updateStartNote();
}

// ビルド画面から「このビルドから最適化する」（key はビルドの条件）
function optimizeFromBuild(key) {
  showView("optimize");
  if (key) selectCondition(key);
  fillStartJobs();
  $("start-job").value = "editor";
  updateStartNote();
  // 編集中のビルドの戦闘の条件を、指定するときの初期値にする（条件で指定していなければ）
  const editor = window.ResoSimBuild && window.ResoSimBuild.current();
  if (!$("battle-override").checked) state.battle = { ...((editor && editor.spec.battle) || {}) };
  renderBattle();
}

// 最適化の結果をビルド画面で開く（出発点を比較の基準にする）
async function openJobInEditor(job) {
  try {
    await window.ResoSimBuild.openJob(job);
    showView("build");
  } catch (error) {
    notify(error.message, true);
  }
}

function showView(name) {
  document.querySelectorAll("nav.views button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  document.querySelectorAll("main.view").forEach((m) => m.classList.toggle("hidden", m.id !== `view-${name}`));
  if (name === "optimize") { fillStartJobs(); refreshRotationPools(); }
}

// ローテーションのプール（results/rotation_pool の名前と本数）を入力の候補に出す
async function refreshRotationPools() {
  let pools = [];
  try { pools = (await api("/api/rotation_pools")).pools; } catch (error) { return; }
  $("rotation-pools").replaceChildren(...pools.map((p) => el("option", { value: p.name }, `${p.name}（${p.count}本）`)));
}

async function refreshBuilds() {
  try { state.builds = (await api("/api/builds")).builds; } catch (error) { state.builds = []; }
  fillStartJobs();
}

function setupForm() {
  const o = state.options;
  $("blocks").replaceChildren(...o.blocks.map((b) =>
    el("label", { class: "check" }, el("input", { type: "checkbox", value: b.name, checked: "" }), b.label)));
  $("method").replaceChildren(...o.methods.map((m) =>
    el("option", { value: m.name }, `${m.name} — ${m.description}`)));
  $("method").value = o.methods.find((m) => m.default).name;
  $("objective").replaceChildren(...o.objectives.map((x) => el("option", { value: x.name }, x.label)));
  document.querySelectorAll("[data-blocks]").forEach((link) => link.addEventListener("click", (event) => {
    event.preventDefault();
    const which = link.dataset.blocks;
    $("blocks").querySelectorAll("input").forEach((box) => { box.checked = which === "all" || box.value === which; });
  }));
  $("condition").addEventListener("change", () => selectCondition($("condition").value));
  $("fix-imagines").addEventListener("change", () => {
    $("imagine-pick").classList.toggle("hidden", !$("fix-imagines").checked);
    updateImagineConditions();
  });
  $("imagine-slots").addEventListener("change", updateImagineConditions);
  $("imagine-refine-add").addEventListener("click", addRefineItem);
  $("imagine-exclude-add").addEventListener("click", addExcludeItem);
  $("battle-override").addEventListener("change", () => {
    if ($("battle-override").checked && !state.battle) state.battle = {};
    renderBattle();
  });
  // 条件の欄のどこを変えても「変更あり」を出し直す
  for (const type of ["change", "input"]) {
    $("condition-panel").addEventListener(type, (event) => {
      if (event.target.id === "condition" || event.target.id === "cond-name") return;
      updateConditionState();
    });
  }
  $("cond-save").addEventListener("click", () => saveCondition(false));
  $("cond-save-new").addEventListener("click", () => saveCondition(true));
  $("cond-delete").addEventListener("click", deleteCondition);
  $("start-job").addEventListener("change", () => { syncConditionToStart(); renderBattle(); updateStartNote(); });
  $("optimize-form").addEventListener("submit", startJob);
  fillConditions();
  const first = o.presets.find((p) => p.season === "s4") || o.presets[0];
  selectCondition(`preset:${first.name}`, { force: true });
  refreshRotationPools();
}

function formRequest() {
  const blocks = [...$("blocks").querySelectorAll("input:checked")].map((b) => b.value);
  const condition = readCondition();
  const request = {
    ...condition,
    blocks,
    method: $("method").value,
    objective: $("objective").value,
    quick: $("quick").checked,
    ranking: $("ranking").checked,
    pattern: $("pattern").value || null,
    workers: $("workers").value ? Number($("workers").value) : null,
    rotation_pool: $("rotation-pool").value.trim() || null,
    start_job: null,
  };
  if (state.cond.id) {
    request.condition_id = state.cond.id;
    request.condition_label = conditionDirty() ? `${state.cond.name}（変更あり）` : state.cond.name;
  } else {
    // プリセットの値を写した条件（表示とビルドの紐づけに使うだけで、引数には使わない）
    request.preset = state.cond.preset;
    request.condition_label = conditionDirty() ? `${state.cond.preset} の値を変更` : `${state.cond.preset} の値`;
  }
  const start = $("start-job").value;
  if (start.startsWith("preset:")) {
    request.start_preset = start.slice(7);
    request.start_label = `プリセット ${request.start_preset} の出発点`;
  } else if (start === "editor") {
    const editor = window.ResoSimBuild.current();
    request.start_spec = editor.spec;
    request.start_label = editor.label;
  } else if (start.startsWith("build:")) {
    request.start_build = start.slice(6);
    request.start_label = $("start-job").selectedOptions[0].textContent;
  } else if (start) {
    request.start_job = start;
  }
  return request;
}

async function startJob(event) {
  event.preventDefault();
  $("form-error").classList.add("hidden");
  try {
    const job = await api("/api/jobs", { method: "POST", body: formRequest() });
    await refreshJobs();
    if (job.status === "queued") {
      // 実行中のジョブはそのまま見せておき、待ち行列に入ったことだけ知らせる
      notify(`待ち行列に入れました（${state.queued.length}件待ち）。前のジョブが終わると順に始まります`);
      if (!state.current) selectJob(job.id);
    } else {
      selectJob(job.id);
    }
  } catch (error) {
    $("form-error").textContent = error.message;
    $("form-error").classList.remove("hidden");
    notify(`最適化を始められませんでした: ${error.message}`, true);
  }
}

// ---- テーマ（システムと同じ／白／黒） -----------------------------------------
const THEME_KEY = "resosim.theme";

function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  else delete root.dataset.theme;
  try {
    if (theme === "light" || theme === "dark") localStorage.setItem(THEME_KEY, theme);
    else localStorage.removeItem(THEME_KEY);
  } catch (e) { /* 保存できなくても今の画面には当たる */ }
}

function setupTheme() {
  const select = $("theme");
  let theme = "system";
  try { theme = localStorage.getItem(THEME_KEY) || "system"; } catch (e) { /* 既定 */ }
  select.value = ["light", "dark"].includes(theme) ? theme : "system";
  applyTheme(select.value);
  select.addEventListener("change", () => applyTheme(select.value));
}

// ---- 履歴 --------------------------------------------------------------
const picked = new Set();   // まとめて削除するために選んだジョブの id（一覧を描き直しても残す）

const isActive = (job) => job.status === "running" || job.status === "queued";

function updatePicked() {
  for (const id of picked) {
    const job = state.jobs.find((j) => j.id === id);
    if (!job || job.status === "running") picked.delete(id);
  }
  const finished = state.jobs.filter((j) => !isActive(j));
  const count = finished.filter((j) => picked.has(j.id)).length;
  const all = $("history-all");
  all.disabled = !finished.length;
  all.checked = finished.length > 0 && count === finished.length;
  all.indeterminate = picked.size > 0 && !all.checked;
  $("history-delete").disabled = !picked.size;
  $("history-delete").textContent = picked.size ? `選んだ${picked.size}件を削除` : "選んだものを削除";
}

async function deletePicked() {
  const jobs = state.jobs.filter((j) => picked.has(j.id));
  if (!jobs.length) return;
  const labeled = jobs.filter((j) => j.name || j.memo).length;
  const queued = jobs.filter((j) => j.status === "queued").length;
  const notes = [labeled ? `名前かメモを付けたもの ${labeled}件` : "", queued ? `待ち行列のもの ${queued}件` : ""].filter(Boolean);
  if (!confirm(`${jobs.length}件を削除しますか？（結果のファイルも消えます）${notes.length ? `\n${notes.join("・")}を含みます。` : ""}`)) return;
  $("history-delete").disabled = true;
  const errors = [];
  for (const job of jobs) {
    try {
      await api(`/api/jobs/${job.id}`, { method: "DELETE" });
      picked.delete(job.id);
      if (state.current === job.id) clearJob();
    } catch (error) { errors.push(`${job.name || job.id}: ${error.message}`); }
  }
  await refreshJobs();
  if (errors.length) notify(`${errors.length}件を削除できませんでした。${errors[0]}`, true);
  else notify(`${jobs.length}件を削除しました`);
}

function setupHistory() {
  $("history-all").addEventListener("change", () => {
    // 実行中・待ち行列のものは「すべて」に含めない（待ち行列のものは1つずつなら選べる）
    const on = $("history-all").checked;
    if (!on) picked.clear();
    else state.jobs.filter((j) => !isActive(j)).forEach((j) => picked.add(j.id));
    document.querySelectorAll("#history tbody .pick input").forEach((box, i) => { box.checked = picked.has(state.jobs[i].id); });
    updatePicked();
  });
  $("history-delete").addEventListener("click", deletePicked);
}

async function refreshJobs() {
  const data = await api("/api/jobs");
  state.jobs = data.jobs;
  state.running = data.running;
  state.queued = data.queued || [];
  $("running-badge").classList.toggle("hidden", !data.running);
  $("running-badge").textContent = state.queued.length ? `実行中（${state.queued.length}件待ち）` : "実行中";
  // 実行中でも始められる（待ち行列に入り、前のジョブが終わると順に始まる）
  $("start-button").textContent = data.running || state.queued.length
    ? `待ち行列に入れる（${state.queued.length + 1}番目に実行）` : "最適化を始める";
  const body = $("history").querySelector("tbody");
  body.replaceChildren(...state.jobs.map((job) => {
    const remove = el("button", {
      title: "削除",
      onclick: async (event) => {
        event.stopPropagation();
        if (!confirm(`${job.name || job.id} を削除しますか？（結果のファイルも消えます）`)) return;
        try { await api(`/api/jobs/${job.id}`, { method: "DELETE" }); } catch (error) { notify(error.message, true); }
        if (state.current === job.id) clearJob();
        refreshJobs();
      },
    }, "削除");
    if (job.status === "running") remove.disabled = true;
    const queuePos = state.queued.indexOf(job.id);
    const open = job.has_result
      ? el("button", { title: "ビルド画面で開く", onclick: (event) => { event.stopPropagation(); openJobInEditor(job); } }, "開く")
      : "";
    const pick = el("input", { type: "checkbox", "aria-label": `${job.name || job.title || job.id} を選ぶ` });
    pick.checked = picked.has(job.id) && job.status !== "running";
    pick.disabled = job.status === "running";
    pick.addEventListener("change", () => {
      if (pick.checked) picked.add(job.id); else picked.delete(job.id);
      updatePicked();
    });
    const row = el("tr", { onclick: () => selectJob(job.id) },
      el("td", { class: "pick", onclick: (event) => event.stopPropagation() }, pick),
      el("td", {}, fmtTime(job.created)),
      el("td", {}, ...(job.name ? [el("b", {}, job.name), el("div", {}, job.title || job.id)] : [job.title || job.id]),
        job.memo ? el("div", { class: "job-memo" }, job.memo) : "",
        el("div", { class: "note" }, describeRequest(job.request))),
      el("td", {}, el("span", { class: `st ${job.status}` }, STATUS_LABELS[job.status] || job.status),
        queuePos >= 0 ? el("div", { class: "note" }, `${queuePos + 1}番目`) : "",
        job.status === "succeeded" ? el("div", { class: isOldVersion(job) ? "old-version" : "note" }, versionText(job)) : ""),
      el("td", { class: "actions" }, open, remove));
    if (job.id === state.current) row.classList.add("selected");
    return row;
  }));
  updatePicked();
  $("history-empty").classList.toggle("hidden", state.jobs.length > 0);
  fillStartJobs();
}

// 心相投影・イマジンの id → 日本語の名前（どのジョブ・シーズンのものでも引く。無ければ id のまま）
function displayName(kind, name) {
  for (const scope of state.options.scopes) {
    const found = scope[kind].find((x) => (x.id ?? x.name) === name);
    if (found) return found.display_name;
  }
  return name;
}

function describeRequest(request) {
  if (!request) return "";
  const parts = [];
  const labels = Object.fromEntries(state.options.blocks.map((b) => [b.name, b.label]));
  if (request.blocks && request.blocks.length !== state.options.blocks.length) {
    parts.push(request.blocks.map((b) => labels[b] || b).join("・") + "だけ");
  }
  if (request.method) parts.push(`手法 ${request.method}`);
  if (request.objective && request.objective !== "mean") parts.push(`目的 ${request.objective}`);
  if (request.condition_label) parts.push(`条件 ${request.condition_label}`);
  if (request.imagines) parts.push(`イマジン固定 ${request.imagines.map((n) => displayName("imagines", n)).join("＋")}`);
  else if (request.imagine_excluded && request.imagine_excluded.length) parts.push(`イマジン除外 ${request.imagine_excluded.length}体`);
  if (request.keep_gear) parts.push("装備の種別・完成度は固定");
  if (request.no_auto_assist) parts.push("オートアシストは足さない");
  if (request.gem_grade) {
    const g = state.options.gem_grades.find((x) => x.name === request.gem_grade);
    parts.push(`刻印 ${g ? g.label : request.gem_grade}`);
  }
  if (request.pattern) parts.push(`心相投影 ${displayName("patterns", request.pattern)}`);
  if (request.rotation_pool) parts.push(`プール ${request.rotation_pool}`);
  if (request.allies && request.allies.length) parts.push(`味方 ${request.allies.join(",")}`);
  if (request.start_label) parts.push(`出発点 ${request.start_label}`);
  if (request.quick) parts.push("動作確認");
  return parts.join(" / ");
}

// ---- 選んだジョブ ------------------------------------------------------
function clearJob() {
  state.current = null;
  clearTimeout(state.timer);
  $("job-body").classList.add("hidden");
  $("job-empty").classList.remove("hidden");
  $("cancel-button").classList.add("hidden");
  $("job-title").textContent = "ジョブ";
}

async function selectJob(id) {
  clearTimeout(state.timer);
  state.current = id;
  state.logOffset = 0;
  state.logText = "";
  state.reportJob = null;   // レポートを表示しているジョブ
  $("log").textContent = "";
  $("report").textContent = "";
  $("summary").classList.add("hidden");
  // 名前とメモは選んだときにだけ入れる（途中で書き直すと入力中のものが消えるため）
  const job = state.jobs.find((j) => j.id === id) || {};
  $("job-name").value = job.name || "";
  $("job-memo").value = job.memo || "";
  $("job-empty").classList.add("hidden");
  $("job-body").classList.remove("hidden");
  document.querySelectorAll("#history tbody tr").forEach((row, i) =>
    row.classList.toggle("selected", state.jobs[i] && state.jobs[i].id === id));
  await poll();
}

async function poll() {
  const id = state.current;
  if (!id) return;
  let job;
  try {
    job = await api(`/api/jobs/${id}`);
    const log = await api(`/api/jobs/${id}/log?offset=${state.logOffset}`);
    if (state.current !== id) return;
    if (log.text) {
      state.logText += log.text;
      state.logOffset = log.offset;
      $("log").textContent = state.logText;
      if ($("follow").checked) $("log").scrollTop = $("log").scrollHeight;
    }
  } catch (error) {
    $("job-status").textContent = error.message;
    return;
  }
  renderJob(job);
  if (job.status === "running" || job.status === "queued") {
    state.timer = setTimeout(poll, job.status === "queued" ? 3000 : 1500);
  } else {
    // 欄の文字では見分けない（実行中に選んでいると「終わると結果が出ます」が入っている）
    if (job.has_report && state.reportJob !== id) {
      const text = await api(`/api/jobs/${id}/report`);
      if (state.current !== id) return;
      state.reportJob = id;
      $("report").textContent = text;
      renderSummary(text);
    }
    refreshJobs();
  }
}

function renderJob(job) {
  $("job-title").textContent = job.name || job.title || job.id;
  const begun = job.started || job.created;
  const elapsed = (job.finished || Date.now() / 1000) - begun;
  const queuePos = (state.queued || []).indexOf(job.id);
  $("job-status").replaceChildren(
    el("span", { class: `st ${job.status}` }, STATUS_LABELS[job.status] || job.status),
    job.status === "queued"
      ? `　${fmtTime(job.created)} に追加・待ち行列の${queuePos + 1}番目（前のジョブが終わると始まります）`
      : (job.started === null && job.status === "cancelled"
        ? `　${fmtTime(job.created)} に追加・実行せずに中止`
        : `　${fmtTime(begun)} 開始・${fmtDuration(elapsed)}`),
    job.returncode ? `・終了コード ${job.returncode}` : "",
    job.name ? el("div", {}, job.title || job.id) : "",
    el("div", { class: "note" }, describeRequest(job.request)),
    job.status === "succeeded" && !isOldVersion(job) ? el("div", { class: "note" }, versionText(job)) : oldVersionNote(job),
  );
  $("cancel-button").classList.toggle("hidden", job.status !== "running" && job.status !== "queued");
  $("cancel-button").textContent = job.status === "queued" ? "待ち行列から外す" : "中止";
  renderProgress(job);
  const downloads = $("downloads");
  downloads.replaceChildren();
  if (job.has_result) {
    downloads.append(el("button", { onclick: () => openJobInEditor(job) }, "ビルド画面で開く（出発点と比べる）"));
    if (!WEB) downloads.append(el("a", { href: `/api/jobs/${job.id}/download/best.pkl` }, "最適解（best.pkl）"));
  }
  if (job.has_report && WEB) downloads.append(el("button", { onclick: () => saveReport(job) }, "レポートをファイルに保存"));
  else if (job.has_report) downloads.append(el("a", { href: `/api/jobs/${job.id}/download/report.txt` }, "レポート（report.txt）"));
  if (!job.has_report) {
    $("report").textContent = job.status === "running" || job.status === "queued"
      ? "終わると結果が出ます。" : "結果はありません（ログを見てください）。";
  }
}

// Web 版: サーバーが無いので、レポートはここでファイルにする
async function saveReport(job) {
  try {
    const url = URL.createObjectURL(new Blob([await api(`/api/jobs/${job.id}/report`)], { type: "text/plain" }));
    el("a", { href: url, download: `${job.id}-report.txt` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { notify(error.message, true); }
}

// optimize.py のログから進み具合を読む
function renderProgress(job) {
  const lines = state.logText.split("\n");
  let round = "", race = "", last = "";
  const accepted = [];
  for (const line of lines) {
    if (!line.trim()) continue;
    last = line.trim();
    let m;
    if ((m = line.match(/^== (第\d+周.*) ==$/))) round = m[1];
    else if ((m = line.match(/^\s+\[(.+?)\] 候補 (\d+)/))) race = `${m[1]}（候補 ${m[2]}）`;
    else if ((m = line.match(/^\s+\[(.+?)\] 最良 ([+-][\d.]+)% ±([\d.]+)%.*→ 採用/))) {
      accepted.push({ round, label: m[1], gain: Number(m[2]), se: Number(m[3]) });
    }
  }
  const phase = job.status === "queued" ? "待ち行列"
    : job.status === "running"
    ? [round, race].filter(Boolean).join(" ・ ") || "準備中"
    : STATUS_LABELS[job.status];
  $("phase").replaceChildren(phase, el("div", { class: "note" }, last));
  $("accepted").querySelector("tbody").replaceChildren(...accepted.map((a) => el("tr", {},
    el("td", {}, a.round.replace(/（.*）/, "")),
    el("td", {}, a.label),
    el("td", { class: `num ${a.gain >= 0 ? "pos" : "neg"}` }, `${a.gain >= 0 ? "+" : ""}${a.gain.toFixed(2)}% ±${a.se.toFixed(2)}%`))));
  $("accepted-empty").classList.toggle("hidden", accepted.length > 0);
}

function renderSummary(report) {
  const pick = (re) => { const m = report.match(re); return m ? m[1] : null; };
  const start = pick(/^出発点.*?: ([\d,]+)/m);
  const best = pick(/^最適化後: ([\d,]+)/m);
  const diff = report.match(/^差: ([+-][\d.]+%) ±([\d.]+%)\s+（シミュレーション ([\d,]+) 本・([\d.]+) 分）/m);
  if (!start || !best) return;
  const million = (s) => (Number(s.replace(/,/g, "")) / 1e6).toFixed(2) + "M";
  const cards = [["出発点", million(start)], ["最適化後", million(best)]];
  if (diff) cards.push(["差", `${diff[1]} ±${diff[2]}`], ["計算量", `${diff[3]} 本・${diff[4]} 分`]);
  $("summary").replaceChildren(...cards.map(([k, v]) =>
    el("div", { class: "card" }, el("div", { class: "k" }, k), el("div", { class: "v" }, v))));
  $("summary").classList.remove("hidden");
}

function setupJobPanel() {
  document.querySelectorAll("#job-body .tabs button").forEach((button) => button.addEventListener("click", () => {
    document.querySelectorAll("#job-body .tabs button").forEach((b) => b.classList.toggle("active", b === button));
    document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("hidden", tab.id !== `tab-${button.dataset.tab}`));
  }));
  // 名前・メモは入力欄を離れたときに保存する（ほかのジョブを押したときも、離れるのが先なので今のジョブに付く）
  for (const [input, key, label] of [["job-name", "name", "名前"], ["job-memo", "memo", "メモ"]]) {
    $(input).addEventListener("change", async () => {
      const id = state.current;
      if (!id) return;
      try {
        const job = await api(`/api/jobs/${id}/label`, { method: "POST", body: { [key]: $(input).value } });
        if (state.current === id) renderJob(job);
        await refreshJobs();
        notify(`${label}を保存しました`);
      } catch (error) { notify(`${label}を保存できませんでした: ${error.message}`, true); }
    });
  }
  $("cancel-button").addEventListener("click", async () => {
    const queued = (state.queued || []).includes(state.current);
    if (!state.current || !confirm(queued ? "このジョブを待ち行列から外しますか？（実行せずに中止になります）" : "このジョブを中止しますか？")) return;
    try { await api(`/api/jobs/${state.current}/cancel`, { method: "POST" }); } catch (error) { notify(error.message, true); }
    poll();
  });
}

async function init() {
  setupTheme();
  try {
    state.options = await api("/api/options");
  } catch (error) {
    document.body.prepend(el("p", { class: "error" }, `選択肢を読めませんでした: ${error.message}`));
    return;
  }
  if (state.options.version) $("app-version").textContent = `v${state.options.version}`;
  if (state.options.season) $("app-season").textContent = `${state.options.season}対応`;
  if (state.options.native_warning) {
    document.body.prepend(el("p", { class: "error" }, `Rust の戦闘を使っていません: ${state.options.native_warning}`));
  }
  document.querySelectorAll("nav.views button").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
  await refreshConditions();
  setupForm();
  setupJobPanel();
  setupHistory();
  await refreshJobs();
  await refreshBuilds();
  const running = state.jobs.find((j) => j.status === "running");
  if (running) selectJob(running.id);
  if (WEB) {
    const { autoWorkers, cores } = window.ResoSimBackend;
    $("workers").placeholder = `自動（${autoWorkers}）`;
    $("workers").max = cores;
  }
  if (WEB && !("Suspending" in WebAssembly)) $("slow-note").classList.remove("hidden");
  setInterval(refreshJobs, 10000);
}

window.ResoSim = {
  api, el, notify, battleEditor, moveBattleConditions, showView, optimizeFromBuild, refreshBuilds, refreshJobs, refreshConditions,
  resolveCondition, conditionLabel, state, fmtTime, imagineGroups, makeDraggable, STATUS_LABELS, WEB,
  versionText, isOldVersion, oldVersionNote,
};
init();
