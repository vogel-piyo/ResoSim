"use strict";
// ビルド編集画面。ビルドは BuildSpec をそのまま写した JSON（webapp/builds.py の spec_to_json）で持ち、
// 変えるたびにサーバーの /api/build/evaluate で組めるかとステータスを確かめる（規則はサーバー側の CharacterBuilder）。
(() => {
  const { api, el, battleEditor, notify } = window.ResoSim;
  const $ = (id) => document.getElementById(id);
  const SVG = "http://www.w3.org/2000/svg";
  const STORAGE_KEY = "resosim.build.v1";
  const IMPRINT_VIEW_KEY = "resosim.imprint_view";

  const B = {
    spec: null,          // 編集中のビルド
    preset: null,        // ビルドの最適化の条件の元のプリセット（価値表のジョブにも渡す）
    condition: null,     // 保存した最適化の条件を選んだときそのキー "cond:<id>"（プリセットのままなら null）
    buildId: null,       // 保存したビルドなら id
    catalog: null,
    evaluation: null,
    tab: "equipment",
    abilityFocus: null,  // 説明を出しているアビリティノード
    oathFocus: null,     // 説明を出している心相儀の段 {step, option}
    evalTimer: null,
    compare: null,       // 比較の基準 {label, spec}（最適化の出発点など）
    diff: null,          // 基準との違い（/api/build/diff）
    origin: null,        // 開いているビルドの出どころ {kind: preset|build|job|base|new, label}
    clean: null,         // 開いた・保存した時点のビルド（未保存の変更の判定に使う）
    imprintView: "list", // 映痕の表示（list: 一覧 / factor: 因子ごと）。ブラウザに覚える
  };

  const ORIGIN_LABELS = {
    build: "保存したビルド", preset: "プリセットの出発点", job: "最適化の結果", base: "比較の基準", new: "新しいビルド",
  };

  function svg(tag, attrs = {}, ...children) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const c of children) node.append(c);
    return node;
  }

  function option(value, label, selected) {
    const o = el("option", { value: value ?? "" }, label);
    if (selected) o.selected = true;
    return o;
  }

  // `missing`（値 → 表示名）を渡すと、今の値が選択肢に無いとき（外したスキルを指す手順など）に
  // その値を印つきで先頭に出す。出さないとブラウザは先頭の選択肢を表示するので画面と中身がずれ、
  // 表示どおりの選択肢を選んでも change が起きず値が直らない
  function select(choices, value, onchange, { empty, missing, missingNote = "装備していない" } = {}) {
    const s = el("select", { onchange: (e) => onchange(e.target.value || null) });
    const has = value !== null && value !== undefined && value !== "";
    if (missing && has && !choices.some((c) => String(c.value) === String(value))) {
      const o = option(value, `${missing(value)}（${missingNote}）`, true);
      o.className = "missing-option";
      s.append(o);
      s.classList.add("bad");
    }
    if (empty !== undefined) s.append(option("", empty, !value));
    for (const c of choices) s.append(option(c.value, c.label, String(c.value) === String(value)));
    return s;
  }

  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        spec: B.spec, preset: B.preset, condition: B.condition, buildId: B.buildId, name: $("b-name").value,
        compare: B.compare, origin: B.origin, clean: B.clean,
      }));
    } catch (e) { /* 保存できなくても動く */ }
  }

  // ---- 開いているビルド（出どころ・未保存の変更・最適化の条件） ------------------------
  const snapshot = () => JSON.stringify({ spec: B.spec, preset: B.preset, condition: B.condition });

  function markClean() {
    B.clean = snapshot();
  }

  function isDirty() {
    return B.clean === null || B.clean !== snapshot();
  }

  // ビルドの最適化の条件のキー（"cond:<id>" か "preset:<名前>"。無ければ null）
  function conditionKey() {
    return B.condition || (B.preset ? `preset:${B.preset}` : null);
  }

  // 最適化の条件として選べるもの（同じジョブ・同じシーズンの保存した条件と、プリセットの値）
  function conditionChoices() {
    const options = window.ResoSim.state.options;
    const presets = options.presets
      .filter((p) => !B.catalog || (p.job === B.catalog.job && p.season === B.catalog.season));
    const scopes = new Set(options.scopes
      .filter((s) => !B.catalog || (s.job === B.catalog.job && s.season === B.catalog.season)).map((s) => s.scope));
    const saved = (window.ResoSim.state.conditions || []).filter((c) => scopes.has(c.condition.scope));
    return [
      ...saved.map((c) => ({ value: `cond:${c.id}`, label: `${c.name}（保存した条件）` })),
      ...presets.map((p) => ({ value: `preset:${p.name}`, label: `${p.name}（プリセット）` })),
    ];
  }

  // exe のウィンドウに、保存していない変更があるかを知らせる（閉じるときに確かめるため。gui.py の WindowApi）
  let reported = null;
  function reportUnsaved() {
    const bridge = window.pywebview && window.pywebview.api;
    if (!bridge || !bridge.set_unsaved || !B.spec) return;
    const unsaved = isDirty();
    if (unsaved === reported) return;
    reported = unsaved;
    bridge.set_unsaved(unsaved);
  }
  window.addEventListener("pywebviewready", reportUnsaved);

  function renderCurrent() {
    reportUnsaved();
    const box = $("b-current");
    if (!box || !B.spec) return;
    const origin = B.origin || { kind: "new", label: "" };
    const name = $("b-name").value.trim();
    const title = origin.kind === "build" ? (name || origin.label) : (origin.label || name || "名前なし");
    const dirty = isDirty();
    const status = origin.kind === "build"
      ? (dirty ? "● 保存した後に変更あり" : "保存済み")
      : (dirty && B.clean !== null ? "● 変更あり・未保存" : "未保存");
    const presetSelect = select(conditionChoices(), conditionKey(), (v) => {
      const c = v && window.ResoSim.resolveCondition(v);
      // 保存した条件はプリセットに付かないので、プリセットは今のまま（価値表のジョブがジョブ・シーズンの既定に使う）
      B.preset = c ? (c.preset || B.preset) : null;
      B.condition = c && c.id ? c.key : null;
      changed();
    }, { empty: "（なし）", missing: (v) => window.ResoSim.conditionLabel(v),
         missingNote: "今は選べません" });
    const info = window.ResoSim.state.options.presets.find((p) => p.name === B.preset);
    presetSelect.title = info ? `元のプリセット ${info.name}: ${info.description}（${info.battle}）` : "";
    box.replaceChildren(
      el("div", { class: "cb-main" },
        el("span", { class: "cb-kind" }, ORIGIN_LABELS[origin.kind] || origin.kind),
        el("span", { class: "cb-name" }, title),
        el("span", { class: `cb-state${status.startsWith("●") ? " dirty" : ""}` }, status),
        origin.kind !== "build" && name ? el("span", { class: "note" }, `保存名「${name}」`) : ""),
      el("label", { class: "cb-preset", title: "このビルドを最適化するときの条件（装備レベルの上限・刻印・イマジンの候補など）。ビルドと一緒に保存し、「最適化」タブの②の初期値になります。条件の作成・編集は「最適化」タブで" },
        el("span", {}, "最適化の条件:"), presetSelect));
    document.title = `${title}${status.startsWith("●") ? " *" : ""} - ResoSim`;
  }

  // ---- 計算が変わったことの知らせ（保存したときの記録と、同じ seed で今測った値を比べる） ------------
  const mega = (v) => `${(v / 1e6).toFixed(2)}M`;
  const percent = (g) => (Math.abs(g) < 0.00005 ? "0.01%未満の差" : `${g > 0 ? "+" : ""}${(g * 100).toFixed(2)}%`);
  let checking = 0;   // 後から開いたビルドの結果だけを出す

  function hideCheck() {
    checking++;
    $("b-check").classList.add("hidden");
    $("b-check").replaceChildren();
  }

  // spec: 保存したままのビルド、measured: その記録、buildId: 記録を直せる保存したビルドなら id
  async function checkCalculation({ spec, measured, buildId = null, name }) {
    hideCheck();
    const mine = checking;
    let r;
    try {
      r = await api("/api/build/check", { method: "POST", body: { spec, measured } });
    } catch (error) { r = { status: "error", error: error.message }; }
    if (mine !== checking || r.status === "same") return;
    if (r.status === "unrecorded" && !buildId) return;   // 記録を持たないファイル・URL
    const title = `「${name || "名前なし"}」`;
    const accept = async (event) => {
      event.target.disabled = true;
      try {
        await api(`/api/builds/${buildId}/measured`, { method: "POST" });
        if (mine === checking) hideCheck();
        note(`${title}の計算の記録を、今の版（v${r.version}）の値にしました`);
      } catch (error) { event.target.disabled = false; note(error.message, true); }
    };
    const button = (label) => (buildId
      ? el("button", { onclick: accept, title: "ビルドの中身は変えず、比べる元の値だけを今の版で測ったものにします" }, label)
      : el("button", { onclick: hideCheck }, "閉じる"));
    const box = $("b-check");
    box.classList.toggle("minor", r.status === "unrecorded");
    const was = r.before ? `保存したとき（v${r.before.version}） ${mega(r.before.mean)}` : "";
    if (r.status === "unrecorded") {
      box.replaceChildren(
        `${title}には保存したときの計算の記録が無いので、その後の更新で計算が変わったかは分かりません。 `,
        button("今の値を記録する"));
    } else if (r.status === "changed") {
      box.replaceChildren(
        el("strong", {}, `${title}を保存した後に、ResoSim の計算が変わりました`),
        el("div", { class: "calc-values" }, `平均ダメージ: ${was} → 今（v${r.version}） ${mega(r.mean)}（`,
          el("b", {}, percent(r.gain)), `。同じ${r.before.runs}本の平均）`),
        el("p", { class: "note" }, "ビルドの中身は変わっていません。以前の数値とは比べられないので、ほかのビルドと比べるときは測り直してください。"),
        r.skills.length ? el("details", {}, el("summary", {}, `値が変わったスキル（${r.skills.length}）`),
          el("table", { class: "stats" }, el("thead", {}, el("tr", {}, el("th", {}, "スキル"),
            el("th", { class: "num" }, "保存したとき"), el("th", { class: "num" }, "今"), el("th", { class: "num" }, "差"))),
          el("tbody", {}, ...r.skills.map((s) => el("tr", {}, el("td", {}, s.name),
            el("td", { class: "num" }, mega(s.before)), el("td", { class: "num" }, mega(s.after)),
            el("td", { class: "num" }, s.before ? percent(s.after / s.before - 1) : "新しく出た")))))) : "",
        button("確認した（今の値を記録する）"));
    } else if (r.status === "failed") {
      box.replaceChildren(
        el("strong", {}, `${title}は、今の版（v${r.version}）では計算できません`),
        el("div", { class: "calc-values" }, `${was}。${r.error}`));
    } else {
      box.replaceChildren(`${title}の計算が保存したときから変わったかを確かめられませんでした: ${r.error}`);
    }
    box.classList.remove("hidden");
    if (r.status === "changed" || r.status === "failed") {
      notify(r.status === "changed" ? `${title}の計算が、保存したときから変わっています（${percent(r.gain)}）` : `${title}は今の版では計算できません`, r.status === "failed");
    }
  }

  // 開いているビルドを置き換える前に、保存していない変更があれば確かめる
  function confirmDiscard(what) {
    if (B.clean === null || !isDirty()) return true;
    return confirm(`今のビルドには保存していない変更があります。${what}と、その変更は消えます。続けますか？`);
  }

  function changed() {
    save();
    renderCurrent();
    clearTimeout(B.evalTimer);
    B.evalTimer = setTimeout(evaluate, 150);
  }

  async function evaluate() {
    const spec = B.spec;
    let result;
    try {
      result = await api("/api/build/evaluate", { method: "POST", body: { spec } });
    } catch (error) {
      result = { ok: false, error: error.message };
    }
    if (spec !== B.spec) return;
    B.evaluation = result;
    renderSide();
    const totals = $("module-totals");
    if (totals) totals.replaceChildren(moduleTotalsTable());
    refreshDiff();
  }

  // ---- 比較（基準のビルドとの違い） ---------------------------------------
  async function refreshDiff() {
    $("b-compare-tab").classList.toggle("hidden", !B.compare);
    if (!B.compare) { B.diff = null; return; }
    const spec = B.spec;
    try {
      B.diff = await api("/api/build/diff", { method: "POST", body: { before: B.compare.spec, after: spec } });
    } catch (error) {
      B.diff = { error: error.message };
    }
    if (spec !== B.spec) return;
    renderCompare();
  }

  function setCompare(compare) {
    B.compare = compare;
    B.baseSim = null;
    save();
    refreshDiff();
    if (!compare && B.tab === "compare") showTab("equipment");
  }

  const OP_MARKS = { added: "＋", removed: "−", changed: "→" };

  function renderCompare() {
    const box = $("b-tab-compare");
    if (!B.compare) { box.replaceChildren(); return; }
    const head = el("div", { class: "build-bar" },
      el("span", {}, "基準: ", el("b", {}, B.compare.label)),
      el("span", { class: "spacer" }),
      el("button", { onclick: () => {
        if (!confirm(`基準「${B.compare.label}」のビルドを開きますか？（今の編集は消えます。必要なら先に保存してください）`)) return;
        const base = B.compare;
        setBuild(JSON.parse(JSON.stringify(base.spec)), { name: "", origin: { kind: "base", label: base.label } });
        note(`基準「${base.label}」を開きました`);
      } }, "基準のビルドを開く"),
      el("button", { onclick: () => setCompare(null) }, "比較をやめる"));
    const d = B.diff;
    if (!d) { box.replaceChildren(head, el("p", { class: "note" }, "比べています…")); return; }
    if (d.error) { box.replaceChildren(head, el("p", { class: "error" }, d.error)); return; }
    const parts = [head, el("p", { class: "note" },
      "基準から変わったところ（＋ 足した・− 外した・→ 変えた）。右の「平均ダメージを測る」は基準も同じ seed で測って差を出します。")];
    if (!d.sections.length) parts.push(el("p", {}, "基準と同じビルドです。"));
    for (const section of d.sections) {
      parts.push(el("h3", {}, section.title));
      parts.push(el("ul", { class: "diff-list" }, ...section.items.map((item) => el("li", { class: `diff-${item.op}` },
        el("span", { class: "diff-mark" }, OP_MARKS[item.op] || ""),
        el("span", {}, item.text),
        item.before !== undefined
          ? el("div", { class: "diff-change" },
            el("span", { class: "diff-before" }, item.before), " → ", el("span", { class: "diff-after" }, item.after),
            item.note ? el("span", { class: "chip" }, item.note) : "")
          : ""))));
    }
    if (d.rotation) {
      parts.push(el("h3", {}, "ローテーションの手順（↻＝周回の先頭）"));
      parts.push(el("ol", { class: "diff-rotation" }, ...d.rotation.map((row) => el("li", { class: `diff-${row.op}` },
        el("span", { class: "diff-mark" }, row.op === "added" ? "＋" : row.op === "removed" ? "−" : ""),
        row.loop ? "↻ " : "", row.text))));
    }
    box.replaceChildren(...parts);
  }

  async function openJob(job) {
    const data = await api(`/api/jobs/${job.id}/build`);
    // 結果は効果ごとの合計しか持たないので、編集中のビルドの個体と合計が同じならその個体を引き継ぐ
    const totals = (B.evaluation && B.evaluation.modules) ? B.evaluation.modules.totals : null;
    const key = (pairs) => JSON.stringify([...pairs].map(([n, t]) => [n, t]).sort());
    if (totals && B.spec && B.spec.module_items) {
      const mine = key(totals.map((r) => [r.name, r.total]));
      for (const spec of [data.spec, data.start]) {
        if (spec && !spec.module_items && spec.modules && key(spec.modules) === mine) {
          spec.module_items = B.spec.module_items.map((c) => c.map((x) => [...x]));
        }
      }
    }
    const preset = job.request && job.request.preset;
    const saved = job.request && job.request.condition_id && window.ResoSim.resolveCondition(`cond:${job.request.condition_id}`);
    const when = window.ResoSim.fmtTime(job.created);
    const label = job.name || `${when} の最適化の結果`;
    await setBuild(data.spec, {
      preset, condition: saved ? saved.key : null, name: label,
      origin: { kind: "job", label: `${label}（${job.id}）` },
    });
    setCompare(data.start ? { label: `${when} の最適化の出発点`, spec: data.start } : null);
    note(data.start
      ? `最適化（${job.id}）の結果を開きました。「比較」タブに出発点との違いがあります`
      : `最適化（${job.id}）の結果を開きました（出発点が保存されていない古いジョブなので比較はありません）`);
    if (window.ResoSim.isOldVersion(job)) notify(window.ResoSim.oldVersionNote(job).textContent);
    showTab(data.start ? "compare" : "equipment");
  }

  // ---- 読み込み ----------------------------------------------------------
  async function loadCatalog(template) {
    if (B.catalog && B.catalog.template === template) return;
    B.catalog = await api(`/api/build/catalog?template=${encodeURIComponent(template)}`);
  }

  // 個体を持たないビルド（合計だけ・テンプレートのまま）に、合計が同じならテンプレートの個体を付ける。
  // 付けないとモジュールのタブに装備しているモジュールが出ない（サーバーの with_module_items と同じ）
  function fillModuleItems(spec) {
    const mc = B.catalog && B.catalog.modules;
    if (!mc || !mc.template_items || (spec.module_items !== undefined && spec.module_items !== null)) return;
    const key = (pairs) => JSON.stringify([...pairs].map(([n, t]) => [n, Number(t)]).sort());
    if (spec.modules === null || spec.modules === undefined || key(spec.modules) === key(mc.template_totals)) {
      spec.module_items = mc.template_items.map((c) => c.map((x) => [...x]));
    }
  }

  // clean: 開いた時点のビルド（省略すると今のビルド＝変更なし。前回の編集を開き直すときは保存しておいたもの）
  // 以前の形（`"twin_rush:0"`）のランクを `skill_ranks` へ移す（サーバーの `normalize_skill_ranks` と同じ形）
  function moveSkillRanks(spec) {
    const cat = B.catalog.skill_ranks;
    const ranked = new Set(cat.skills.map((s) => s.name));
    const ranks = { ...(spec.skill_ranks || {}) };
    spec.skills = spec.skills.map((s) => {
      const [name, grade] = s.split(":");
      if (grade === undefined || !ranked.has(name)) return s;
      ranks[name] = [Number(grade), (ranks[name] || [0, cat.max_level])[1]];
      return name;
    });
    spec.skill_ranks = ranks;
  }

  async function setBuild(spec, { preset, condition = null, buildId = null, name = "", origin = null, clean } = {}) {
    await loadCatalog(spec.template);
    hideCheck();
    fillModuleItems(spec);
    moveSkillRanks(spec);
    Object.assign(spec, window.ResoSim.moveBattleConditions(spec.allies || [], spec.battle));
    B.spec = spec;
    if (preset !== undefined) {
      B.preset = preset;
      B.condition = condition;
    }
    B.buildId = buildId;
    B.origin = origin || (buildId ? { kind: "build", label: name } : { kind: "new", label: name });
    $("b-name").value = name;
    B.abilityFocus = null;
    B.oathFocus = null;
    renderAll();
    if (clean === undefined) markClean();
    else B.clean = clean;
    changed();
  }

  function fillSources() {
    const sel = $("b-source");
    const previous = sel.value;
    sel.replaceChildren();
    const presets = window.ResoSim.state.options.presets;
    const group = (label) => el("optgroup", { label });
    const saved = group("保存したビルド");
    const s4 = group("プリセットの出発点のビルド");
    for (const b of window.ResoSim.state.builds || []) {
      saved.append(option(`build:${b.id}`, `${b.name}${b.id === B.buildId ? "（開いている）" : ""}`));
    }
    for (const p of presets) s4.append(option(`preset:${p.name}`, p.name));
    if (saved.children.length) sel.append(saved);
    sel.append(s4);
    if ([...sel.options].some((o) => o.value === previous)) sel.value = previous;
  }

  async function loadSource() {
    const value = $("b-source").value;
    const picked = $("b-source").selectedOptions[0];
    if (!confirmDiscard(`「${picked ? picked.textContent : value}」を開く`)) return;
    try {
      if (value.startsWith("preset:")) {
        const data = await api(`/api/build/preset?name=${encodeURIComponent(value.slice(7))}`);
        await setBuild(data.spec, { preset: data.preset, origin: { kind: "preset", label: `${data.preset} の出発点` } });
        note(`プリセット ${data.preset} の出発点のビルドを開きました（${data.description}）。保存すると自分のビルドになります`);
      } else if (value.startsWith("build:")) {
        const data = await api(`/api/builds/${value.slice(6)}`);
        await setBuild(data.spec, { preset: data.preset, condition: data.condition || null, buildId: data.id, name: data.name });
        note(`保存したビルド「${data.name}」を開きました`);
        checkSaved(data);
      }
      fillSources();
      $("b-source").value = value;
    } catch (error) {
      note(error.message, true);
    }
  }

  const checkSaved = (record) => checkCalculation(
    { spec: record.spec, measured: record.measured, buildId: record.id, name: record.name });

  // 上の欄に書き、画面の右下にも出す（タブの下の方で起きたエラーにも気づけるように）
  function note(text, isError = false) {
    $("b-note").textContent = text;
    $("b-note").classList.toggle("error", isError);
    notify(text, isError);
  }

  // 上書きになる保存は確かめる（キャンセルなら false）。返す id へ保存する（null なら新しく作る）
  function confirmOverwrite(name, asNew) {
    const builds = window.ResoSim.state.builds || [];
    const when = (b) => (b && b.saved ? `（${new Date(b.saved * 1000).toLocaleString()} に保存）` : "");
    if (!asNew && B.buildId) {
      const current = builds.find((b) => b.id === B.buildId);
      if (current) {
        const rename = current.name !== name ? `\n名前は「${name}」に変わります。` : "";
        return confirm(`保存したビルド「${current.name}」${when(current)}を上書きしますか？${rename}\n（元のビルドを残すときは「別名で保存」）`)
          ? { id: B.buildId } : null;
      }
    }
    const same = builds.find((b) => b.name === name && b.id !== (asNew ? null : B.buildId));
    if (same) {
      if (asNew) {
        return confirm(`同じ名前のビルド「${name}」${when(same)}が既にあります。同じ名前のまま別のビルドとして保存しますか？`)
          ? { id: null } : null;
      }
      return confirm(`同じ名前のビルド「${name}」${when(same)}が既にあります。上書きしますか？\n（両方残すときは「別名で保存」）`)
        ? { id: same.id } : null;
    }
    return { id: asNew ? null : B.buildId };
  }

  async function saveBuild(asNew) {
    const name = $("b-name").value.trim() || "名前なし";
    await window.ResoSim.refreshBuilds();   // ほかのタブで保存したものも見て確かめる
    const target = confirmOverwrite(name, asNew);
    if (!target) { note("保存をやめました"); return; }
    try {
      const saved = await api("/api/builds", {
        method: "POST",
        body: { name, spec: B.spec, preset: B.preset, condition: B.condition, id: target.id },
      });
      B.buildId = saved.id;
      B.origin = { kind: "build", label: name };
      hideCheck();   // 今の版で測った記録と一緒に保存された
      markClean();
      save();
      renderCurrent();
      await window.ResoSim.refreshBuilds();
      fillSources();
      $("b-source").value = `build:${saved.id}`;
      note(`「${name}」を保存しました`);
    } catch (error) {
      note(error.message, true);
    }
  }

  // ---- ファイル・共有の URL（どちらも中身は保存したビルドのファイルと同じ形） ----------------
  const SHARE_PREFIX = "#c";       // #c<辞書の番号>=<符号>（webapp/share.py）
  const OLD_SHARE_PREFIX = "#b=";   // 以前の形（辞書なしの deflate）。開くだけ
  const SHARE_LIMIT = 100000;       // これより長い URL は開かない（ビルドは千文字ほど）

  // 今のビルドと計算の記録（後で開いたときに、計算が変わっていれば分かるように）
  async function recordOf(extra) {
    const record = JSON.parse(JSON.stringify({ ...extra, preset: B.preset, spec: B.spec }));
    const { measured } = await api("/api/build/measure", { method: "POST", body: { spec: record.spec } });
    return measured ? { ...record, measured } : record;
  }

  async function exportBuild() {
    const name = $("b-name").value.trim() || "ビルド";
    let record;
    try {
      record = await recordOf({ name, saved: Date.now() / 1000 });
    } catch (error) { note(`書き出せませんでした: ${error.message}`, true); return; }
    const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)], { type: "application/json" }));
    el("a", { href: url, download: `ResoSim_${name.replace(/[\\/:*?"<>|]/g, "_")}.json` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    note(`「${name}」をファイルに書き出しました`);
  }

  // record を確かめてから開く（what は確かめの文・知らせに出す名前）
  async function openRecord(record, what) {
    if (!record || typeof record !== "object") throw new Error("ResoSim のビルドのファイルではありません");
    const data = await api("/api/build/open", { method: "POST", body: record });
    if (!confirmDiscard(`${what}を開く`)) return;
    await setBuild(data.spec, { preset: data.preset, name: data.name, origin: { kind: "new", label: data.name } });
    note(`${what}を開きました。残すときは「保存」してください`);
    checkCalculation({ spec: data.spec, measured: data.measured, name: data.name });
  }

  async function importBuild(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    try {
      let record;
      try { record = JSON.parse(await file.text()); } catch (e) { throw new Error("JSON として読めません"); }
      await openRecord(record, `ファイル「${file.name}」のビルド`);
    } catch (error) { note(`ファイルを開けませんでした: ${error.message}`, true); }
  }

  const through = async (bytes, stream) =>
    new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());

  async function shareBuild() {
    try {
      const record = await recordOf({ name: $("b-name").value.trim() });
      const { code } = await api("/api/build/share", { method: "POST", body: record });
      const url = location.href.split("#")[0] + SHARE_PREFIX + code;
      try {
        await navigator.clipboard.writeText(url);
        note(`このビルドの URL をコピーしました（${url.length}文字）`);
      } catch (e) { prompt("この URL をコピーしてください", url); }
    } catch (error) { note(`URL を作れませんでした: ${error.message}`, true); }
  }

  async function oldSharedRecord(code) {
    try {
      const packed = Uint8Array.from(atob(code.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
      return JSON.parse(new TextDecoder().decode(await through(packed, new DecompressionStream("deflate-raw"))));
    } catch (e) { throw new Error("URL が途中で切れているか、壊れています"); }
  }

  // 開いた URL にビルドが入っていれば開く（# の後ろはサーバーへ送られない）
  async function openShared() {
    const hash = location.hash;
    const old = hash.startsWith(OLD_SHARE_PREFIX);
    if (!old && !/^#c\d+=/.test(hash)) return;
    history.replaceState(null, "", location.href.split("#")[0]);   // 読み込み直したときに編集中のビルドを置き換えない
    try {
      if (hash.length > SHARE_LIMIT) throw new Error("URL が長すぎます");
      const record = old ? await oldSharedRecord(hash.slice(OLD_SHARE_PREFIX.length))
        : await api("/api/build/unshare", { method: "POST", body: { code: hash.slice(SHARE_PREFIX.length) } });
      await openRecord(record, record.name ? `共有されたビルド「${record.name}」` : "共有されたビルド");
    } catch (error) { note(`共有の URL を開けませんでした: ${error.message}`, true); }
  }

  async function deleteBuild() {
    const value = $("b-source").value;
    if (!value.startsWith("build:")) { note("削除できるのは保存したビルドだけです（出発点で選んでください）", true); return; }
    const label = $("b-source").selectedOptions[0].textContent;
    if (!confirm(`保存したビルド「${label}」を削除しますか？`)) return;
    await api(`/api/builds/${value.slice(6)}`, { method: "DELETE" });
    if (B.buildId === value.slice(6)) {
      B.buildId = null;
      B.origin = { kind: "new", label: "" };
      B.clean = null;
      hideCheck();
      save();
      renderCurrent();
    }
    await window.ResoSim.refreshBuilds();
    fillSources();
    note(`「${label}」を削除しました`);
  }

  // ---- 右の欄 ------------------------------------------------------------
  function renderSide() {
    const ev = B.evaluation;
    const body = $("b-stats").querySelector("tbody");
    $("b-error").classList.toggle("hidden", !ev || ev.ok);
    if (!ev) return;
    if (!ev.ok) $("b-error").textContent = `組めません: ${ev.error}`;
    updateRotationStatus();
    updateBaseStatus();
    updateBattleSummary();
    updateSubStatValues();
    if (!ev.stats) {
      body.replaceChildren();
      $("b-counters").replaceChildren();
      return;
    }
    // ゲームのステータス画面と同じ順・同じ区切り（組ごとに線を引く）
    body.replaceChildren(...ev.stats.flatMap((group) => group.map((row, i) => el("tr", { class: i ? "" : "group" },
      el("th", {}, row.label),
      el("td", { class: "num" }, row.unit === "%" ? `${row.value.toFixed(2)}%` : row.value.toLocaleString())))));
    const counters = [];
    const ap = ev.ability_points;
    counters.push(`アビリティ ${ap.used}/${ap.limit ?? "-"}`);
    const labels = Object.fromEntries((B.catalog.factors || []).map((f) => [f.type, f.type_label]));
    for (const [type, slot] of Object.entries(ev.factor_slots)) {
      counters.push(`${labels[type] || type} ${slot.used}/${slot.capacity}`);
    }
    if (B.catalog.imprints.length) {
      const used = B.spec.imprints.length;
      const total = ev.circuits.reduce((a, b) => a + b, 0) + (B.spec.extra_imprint_circuits || 0);
      counters.push(`映痕 ${used}/${total}`);
    }
    $("b-counters").replaceChildren(...counters.map((c) => el("span", { class: "chip" }, c)));
  }

  async function simulate() {
    const button = $("b-simulate");
    button.disabled = true;
    const runs = Number($("b-runs").value);
    $("b-sim").textContent = `${runs}本を測っています…`;
    try {
      const sent = currentRotation();
      const deadKey = JSON.stringify({ steps: sent.steps, loopFrom: sent.loop_from, skills: B.spec.skills });
      const body = { spec: B.spec, runs };
      if (B.compare) body.baseline = B.compare.spec;
      const r = await api("/api/build/simulate", { method: "POST", body });
      B.deadSteps = { key: deadKey, indices: r.dead_steps || [] };
      renderRotation();
      const total = r.skills.reduce((a, s) => a + s.damage, 0) || 1;
      const head = el("div", { class: "cards" },
        el("div", { class: "card" }, el("div", { class: "k" }, `平均（${r.runs}本）`),
          el("div", { class: "v" }, `${(r.mean / 1e6).toFixed(2)}M`),
          el("div", { class: "note" }, `±${(r.standard_error / 1e6).toFixed(2)}M`)),
        el("div", { class: "card" }, el("div", { class: "k" }, r.duration ? `DPS（${r.duration}秒）` : "DPS"),
          el("div", { class: "v" }, r.dps ? `${(r.dps / 1e3).toFixed(0)}K` : "—"),
          el("div", { class: "note" }, `${r.seconds.toFixed(1)}秒で計算`)));
      if (r.baseline) {
        const g = r.baseline.gain * 100, se = r.baseline.gain_se * 100;
        const significant = Math.abs(g) > 2 * se;
        head.append(el("div", { class: `card ${significant ? (g > 0 ? "good" : "bad") : ""}` },
          el("div", { class: "k" }, "基準との差"),
          el("div", { class: "v" }, `${g >= 0 ? "+" : ""}${g.toFixed(2)}%`),
          el("div", { class: "note" }, `±${se.toFixed(2)}%（基準 ${(r.baseline.mean / 1e6).toFixed(2)}M）`)));
      }
      const table = el("table", { class: "stats" }, el("thead", {}, el("tr", {},
        el("th", {}, "スキル"), el("th", { class: "num", style: "white-space: nowrap" }, "ダメージ"), el("th", { class: "num", style: "white-space: nowrap" }, "割合"), el("th", { class: "num", style: "white-space: nowrap" }, "ヒット"))),
        el("tbody", {}, ...r.skills.map((s) => el("tr", {},
          el("td", {}, s.display_name),
          el("td", { class: "num" }, `${(s.damage / 1e6).toFixed(2)}M`),
          el("td", { class: "num" }, `${(s.damage / total * 100).toFixed(1)}%`),
          el("td", { class: "num" }, s.count.toFixed(0))))));
      const deadNote = (r.dead_steps || []).length
        ? el("p", { class: "note" }, `ローテーションの ${r.dead_steps.map((i) => i + 1).join("・")} 番目の手は一度も出ませんでした（ローテーションのタブに印が付きます）`)
        : "";
      $("b-sim").replaceChildren(head, deadNote, table);
    } catch (error) {
      $("b-sim").replaceChildren(el("p", { class: "error" }, error.message));
    } finally {
      button.disabled = false;
    }
  }

  // ---- 装備 --------------------------------------------------------------
  const RARITY_LABELS = { red: "赤", gold: "金", purple: "紫", blue: "青" };
  const GRADE_LABELS = { normal: "通常", sei: "精", kiwami: "極" };

  // 装備のステータス1〜3の値（完成度込み。サーバーが評価で返す）を、装備カードの値の欄に入れる
  function updateSubStatValues() {
    const values = (B.evaluation && B.evaluation.sub_stat_values) || {};
    for (const span of document.querySelectorAll("#equipment-grid [data-sub-stat]")) {
      const [slot, stage] = span.dataset.subStat.split(":");
      const found = (values[slot] || []).find((v) => v.stage === Number(stage));
      span.textContent = found ? `+${found.value.toLocaleString()}` : "—";
    }
  }

  function renderEquipment() {
    const grid = $("equipment-grid");
    const season = B.catalog.season;
    grid.replaceChildren(...B.catalog.equipment.map((slotInfo) => {
      const index = B.spec.equipment.findIndex((p) => p.slot === slotInfo.slot);
      const piece = B.spec.equipment[index];
      const card = el("div", { class: "equip-card" }, el("h3", {}, slotInfo.display_name));
      // 精錬は部位のレベル（装備とは別。装備を外してもレベルは残るが、装備が無い部位では効かない）
      const refineLevel = (B.spec.refinement || {})[slotInfo.slot] || 0;
      const refineRow = el("label", { class: "row" }, el("span", {}, "精錬 Lv（0〜30）"), numberInput(refineLevel, (v) => {
        const lv = Math.max(0, Math.min(30, Math.round(v) || 0));
        const refinement = { ...(B.spec.refinement || {}) };
        if (lv) refinement[slotInfo.slot] = lv; else delete refinement[slotInfo.slot];
        B.spec.refinement = refinement;
        renderEquipment();
        changed();
      }, { step: "1" }));
      const refineNote = refineLevel && slotInfo.refinement
        ? el("p", { class: "note effect" }, `精錬: ${slotInfo.refinement[refineLevel]}`) : null;
      const set = (changes) => {
        B.spec.equipment[index] = { ...piece, ...changes };
        renderEquipment();
        changed();
      };
      // S4 の金品質の極の武器はステータス1・2が組で決まる（クラスの2つの型の推奨ステータス）。紫品質は自由
      const pairsOf = (lv, quality) => (lv.sub_stat_pairs && (quality || "gold") === "gold" ? lv.sub_stat_pairs : null);
      const partners = (pairs, first) => pairs.filter((p) => p[0] === first).map((p) => p[1]);
      // 種別・レベル・品質を変えたら、段の数と選べるものに合わせて直す
      const conform = (k, lv, base) => {
        const quality = lv.purple ? base.quality || "gold" : "gold";
        const subs = [];
        lv.stages.forEach((stage, i) => {
          const keep = base.sub_stats[i];
          if (stage.optional && (keep === null || keep === undefined) && i < base.sub_stats.length) { subs.push(null); return; }
          // 選べないものは、前の段と違うものから選ぶ（ステータス1・2は同じにできない）
          subs.push(stage.choices.some((c) => c.name === keep) ? keep
            : (stage.choices.find((c) => !subs.includes(c.name)) || stage.choices[0]).name);
        });
        const pairs = pairsOf(lv, quality);
        if (pairs && !pairs.some((p) => p[0] === subs[0] && p[1] === subs[1])) {
          const pair = pairs.find((p) => p[0] === subs[0]) || pairs[0];
          subs[0] = pair[0];
          subs[1] = pair[1];
        }
        const rare = lv.rare_stats.find((r) => r.name === base.rare_stat);
        return {
          kind: k.name, level: lv.level, sub_stats: subs,
          rare_stat: rare ? base.rare_stat : null,
          // レイド装備のシリーズは「なし」が無い（S3 は2種類、S4 は1種類）
          series: lv.series.some((r) => r.name === base.series) ? base.series : (lv.series.length ? lv.series[0].name : null),
          // 完成度・紫品質は S4 の極・匠だけ（無いレベルへ移したら金・100に戻す）
          quality,
          completeness: lv.completeness ? base.completeness || 100 : 100,
          ...(lv.purple && base.quality === "purple" ? { rare_stat: null } : {}),
          // 武器改造の4枠（蒼海・暁光の武器）。選べないものは空きにする。型で決まっている枠（S2 の蒼海）はその効果
          mods: (lv.mods || []).length
            ? lv.mods.map((slot, i) => (slot.fixed ? slot.choices[0].name
              : slot.choices.some((c) => c.name === (base.mods || [])[i]) ? base.mods[i] : null))
            : [],
        };
      };
      const row = (label, control) => el("label", { class: "row" }, el("span", {}, label), control);
      const REMOVE = "なし（外す）";
      if (!piece) {
        // 装備していない部位: 種別を選ぶとその種別の一番上のレベルで着ける
        card.append(row("種別", select(slotInfo.kinds.map((k) => ({ value: k.name, label: k.display_name })), null, (v) => {
          if (!v) return;
          const k = slotInfo.kinds.find((x) => x.name === v);
          const base = { slot: slotInfo.slot, sub_stats: [], rare_stat: null, gem: null, gem_grade: null, series: null, mods: [] };
          B.spec.equipment.push({ ...base, ...conform(k, k.levels[k.levels.length - 1], base) });
          renderEquipment();
          changed();
        }, { empty: REMOVE })));
        card.append(refineRow);
        if (refineNote) card.append(refineNote);
        if (refineLevel) card.append(el("p", { class: "note" }, "装備が無いので精錬は効きません"));
        return card;
      }
      const kind = slotInfo.kinds.find((k) => k.name === piece.kind) || slotInfo.kinds[0];
      const level = kind.levels.find((l) => l.level === piece.level) || kind.levels[kind.levels.length - 1];
      // 紫品質の極は種別の選択肢で「紫」として別に出す（紫・極・匠…の順）。中身は種別 kyoku・品質 purple
      const PURPLE = "kyoku:purple";
      const purpleLevels = (k) => k.levels.filter((l) => l.purple);
      const isPurple = piece.quality === "purple" && level.purple;
      const kindChoices = [];
      for (const k of slotInfo.kinds) {
        if (k.name === "kyoku" && purpleLevels(k).length) kindChoices.push({ value: PURPLE, label: "紫" });
        kindChoices.push({ value: k.name, label: k.display_name });
      }
      card.append(row("種別", select(kindChoices, isPurple ? PURPLE : kind.name, (v) => {
        if (!v) {
          // 外す（精錬のレベルは部位に残る）
          B.spec.equipment.splice(index, 1);
          renderEquipment();
          changed();
          return;
        }
        if (v === PURPLE) {
          const k = slotInfo.kinds.find((x) => x.name === "kyoku");
          const lvs = purpleLevels(k);
          const lv = lvs.find((l) => l.level === piece.level) || lvs[lvs.length - 1];
          set(conform(k, lv, { ...piece, quality: "purple", rare_stat: null, completeness: Math.min(piece.completeness || 100, 80) }));
          return;
        }
        const k = slotInfo.kinds.find((x) => x.name === v);
        const lv = (k.name === kind.name && k.levels.find((l) => l.level === piece.level)) || k.levels[k.levels.length - 1];
        set(conform(k, lv, { ...piece, quality: "gold" }));
      }, { empty: REMOVE })));
      const levelChoices = isPurple ? purpleLevels(kind) : kind.levels;
      card.append(row("レベル", select(
        levelChoices.map((l) => ({ value: l.level, label: `${l.level}${l.season !== season ? `（${l.season.toUpperCase()}）` : ""}` })),
        level.level, (v) => set(conform(kind, kind.levels.find((l) => l.level === Number(v)), piece)))));
      if (level.completeness) {
        const max = piece.quality === "purple" ? 80 : 100;
        card.append(row(`完成度（1〜${max}）`, numberInput(piece.completeness ?? 100, (v) =>
          set({ completeness: Math.max(1, Math.min(max, Math.round(v) || max)) }), { step: "1" })));
      }
      if (level.series.length) {
        card.append(row("シリーズ", select(level.series.map((r) => ({ value: r.name, label: r.display_name })),
          piece.series || level.series[0].name, (v) => set({ series: v }))));
      }
      const pairs = pairsOf(level, piece.quality);
      const stageRow = (stage, control) => row(stage.label, el("span", { class: "sub-stat" }, control,
        el("span", { class: "sub-value", "data-sub-stat": `${slotInfo.slot}:${stage.stage}` }, "—")));
      // 型で決まっている段（レイド装備・レイド武器・蒼海・暁光のステータス1・2）は値だけ見せる
      for (const stage of level.fixed_stages) {
        card.append(stageRow(stage, el("span", { class: "fixed-stat", title: "クラスの型で決まっています" }, stage.display_name)));
      }
      level.stages.forEach((stage, i) => {
        // 組で決まる武器は、ステータス1は組の1つめに出るもの、ステータス2はステータス1と組になるものだけ
        let choices = stage.choices;
        if (pairs && i === 0) choices = choices.filter((c) => pairs.some((p) => p[0] === c.name));
        if (pairs && i === 1) choices = choices.filter((c) => partners(pairs, piece.sub_stats[0]).includes(c.name));
        card.append(stageRow(stage, select(choices.map((c) => ({ value: c.name, label: c.display_name })),
          piece.sub_stats[i], (v) => {
            const subs = [...piece.sub_stats];
            subs[i] = v;
            if (pairs && i === 0 && !partners(pairs, v).includes(subs[1])) subs[1] = partners(pairs, v)[0];
            set({ sub_stats: subs });
          },
          stage.optional ? { empty: "なし（改鋳していない）" } : {})));
      });
      if (pairs) card.append(el("p", { class: "note" }, "金品質の武器のステータス1・2はクラスの型の推奨ステータスの組だけ"));
      if (level.rare_stats.length && piece.quality !== "purple") {
        // 値も出す（レイド武器の候補は名前に値が入っているので value_text が無い）
        const rareLabel = (r) => (r.value_text ? `${r.display_name} ${r.value_text}` : r.display_name);
        card.append(row("レア", select(level.rare_stats.map((r) => ({ value: r.name, label: rareLabel(r) })),
          piece.rare_stat, (v) => set({ rare_stat: v }), { empty: "なし" })));
      }
      (level.mods || []).forEach((slot, i) => {
        card.append(row(slot.label, select(slot.choices.map((c) => ({ value: c.name, label: c.display_name })),
          (piece.mods || [])[i] ?? null, (v) => {
            const mods = level.mods.map((_, j) => (piece.mods || [])[j] ?? null);
            mods[i] = v || null;
            set({ mods });
          }, { empty: "なし" })));
      });
      // 過去のシーズンのジェム（S4 のビルドに S3 のジェム）も着けられる（値はそのまま）。今のシーズンのものを先に並べる
      const gems = [...slotInfo.gems.filter((g) => g.season === season), ...slotInfo.gems.filter((g) => g.season !== season)];
      const gem = slotInfo.gems.find((g) => g.name === piece.gem);
      const grade = piece.gem_grade || "normal";
      const gemEffect = (g) => g.effects[g.grades.includes(grade) ? grade : g.grades[0]];
      card.append(row("刻印", select(
        gems.map((g) => ({ value: g.name, label: `${g.rarity ? `[${RARITY_LABELS[g.rarity]}] ` : ""}${g.display_name}${g.season !== season ? `（${g.season.toUpperCase()}）` : ""} — ${gemEffect(g)}` })),
        piece.gem, (v) => {
          const g = slotInfo.gems.find((x) => x.name === v);
          set({ gem: v, gem_grade: g && !g.grades.includes(piece.gem_grade) ? g.grades[0] : (v ? piece.gem_grade || "normal" : null) });
        }, { empty: "なし" })));
      if (gem) {
        card.append(row("等級", select(gem.grades.map((g) => ({ value: g, label: `${GRADE_LABELS[g] || g} — ${gem.effects[g]}` })),
          piece.gem_grade || "normal", (v) => set({ gem_grade: v }))));
        card.append(el("p", { class: "note effect" }, `効果: ${gem.effects[grade] || gem.effects[gem.grades[0]]}`));
      }
      card.append(refineRow);
      if (refineNote) card.append(refineNote);
      return card;
    }));
  }

  // ---- スキル・イマジン -----------------------------------------------------
  // スキルのランク（G0〜G6。倍率）とレベル（Lv1〜30。固定値）。`B.spec.skill_ranks` に、G6・Lv30 でないものだけ書く。
  // キャラクターの性質なので、装備を外しても値は残る
  function rankOf(name) {
    const cat = B.catalog.skill_ranks;
    return (B.spec.skill_ranks || {})[name] || [cat.max_grade, cat.max_level];
  }

  // null の方は変えない
  function setRank(names, newGrade, newLevel) {
    const cat = B.catalog.skill_ranks;
    const ranks = { ...(B.spec.skill_ranks || {}) };
    for (const name of names) {
      const [oldGrade, oldLevel] = rankOf(name);
      const [grade, level] = [newGrade ?? oldGrade, newLevel ?? oldLevel];
      if (grade === cat.max_grade && level === cat.max_level) delete ranks[name];
      else ranks[name] = [grade, level];
    }
    B.spec.skill_ranks = ranks;
    renderSkills();
    changed();
  }

  // G と Lv の選択（`onchange(ランク, レベル)`）。null を渡すと「—」を出す
  function rankInputs(grade, level, onchange, label) {
    const cat = B.catalog.skill_ranks;
    const grades = Array.from({ length: cat.max_grade + 1 }, (_, i) => ({ value: i, label: `G${i}` }));
    const levels = Array.from({ length: cat.max_level }, (_, i) => ({ value: i + 1, label: `Lv${i + 1}` }));
    const number = (v) => (v === null ? null : Number(v));
    const levelSelect = select(levels, level, (v) => onchange(grade, number(v)), level === null ? { empty: "Lv —" } : {});
    const gradeSelect = select(grades, grade, (v) => onchange(number(v), level), grade === null ? { empty: "G —" } : {});
    levelSelect.setAttribute("aria-label", `${label}のレベル`);
    gradeSelect.setAttribute("aria-label", `${label}のランク`);
    return [levelSelect, gradeSelect];
  }

  // 1つのスキルの行: 選択（か名前）・Lv・G と、そのときの値
  function rankedSkill(name, control) {
    const info = name && B.catalog.skill_ranks.skills.find((s) => s.name === name);
    if (!info) return el("div", { class: "ranked-skill" }, control);
    const [grade, level] = rankOf(name);
    const values = info.values.map((v) => `${v.label} ${v.rates[grade]}${v.fixed ? `+${v.fixed[level - 1].toLocaleString()}` : ""}`);
    return el("div", { class: "ranked-skill" }, control,
      ...rankInputs(grade, level, (g, l) => setRank([name], g, l), info.display_name),
      el("p", { class: "note effect" }, values.join("・")));
  }
  function renderSkills() {
    const cat = B.catalog;
    const mastery = new Set(cat.mastery.choices.map((c) => c.name));
    const imagineNames = new Set(cat.imagines.choices.map((c) => c.name));
    const base = (n) => n.split(":")[0];
    const masterySkills = B.spec.skills.filter((s) => mastery.has(s));
    const imagines = B.spec.skills.filter((s) => imagineNames.has(base(s)));
    const others = B.spec.skills.filter((s) => !mastery.has(s) && !imagineNames.has(base(s)));
    const write = (m, i) => { B.spec.skills = [...i, ...m, ...others]; renderSkills(); renderRotation(); changed(); };

    const masteryBox = el("div", { class: "slot-row wide" });
    for (let i = 0; i < cat.mastery.capacity; i++) {
      masteryBox.append(rankedSkill(masterySkills[i], select(
        cat.mastery.choices.filter((c) => c.name === masterySkills[i] || !masterySkills.includes(c.name))
          .map((c) => ({ value: c.name, label: c.display_name })),
        masterySkills[i], (v) => { const m = [...masterySkills]; if (v) m[i] = v; else m.splice(i, 1); write(m.filter(Boolean), imagines); },
        { empty: "（空き）" })));
    }
    const autoBox = el("div", { class: "slot-row wide" }, ...cat.skill_ranks.skills.filter((s) => s.auto)
      .map((s) => rankedSkill(s.name, el("span", { class: "skill-name" }, s.display_name))));
    // まとめて変える（変えた方だけを全部のスキルに当てる。装備していないスキルも）
    const all = el("div", { class: "rank-all" }, el("span", {}, "まとめて変える"),
      ...rankInputs(null, null, (g, l) => setRank(cat.skill_ranks.skills.map((s) => s.name), g, l), "すべてのスキル"));
    const imagineSelect = (choices, value, onchange) => el("select", { onchange: (e) => onchange(e.target.value || null) },
      option("", "（空き）", !value),
      ...window.ResoSim.imagineGroups(choices, (c) => option(c.name, c.display_name, c.name === value)));
    const imagineBox = el("div", { class: "slot-row wide" });
    for (let i = 0; i < cat.imagines.capacity; i++) {
      const [name, refine] = (imagines[i] || "").split(":");
      imagineBox.append(el("div", { class: "pair" },
        imagineSelect(cat.imagines.choices.filter((c) => c.name === name || !imagines.map(base).includes(c.name)), name, (v) => { const m = [...imagines]; if (v) m[i] = refine ? `${v}:${refine}` : v; else m.splice(i, 1); write(masterySkills, m.filter(Boolean)); }),
        select([0, 1, 2, 3, 4, 5].map((r) => ({ value: r, label: `${r}凸` })), refine ?? 5,
          (v) => { if (!name) return; const m = [...imagines]; m[i] = Number(v) === 5 ? name : `${name}:${v}`; write(masterySkills, m); })));
    }
    $("b-tab-skills").replaceChildren(
      el("h3", {}, `マスタリースキル（${cat.mastery.capacity}枠）`),
      el("p", { class: "note" }, "ランク（G）は倍率、レベル（Lv）は固定値だけを変えます。クリムゾンインパクト・炎舞エリアはラーヴァインパクト、クリムゾンブロウはスパイラルブロウのランク・レベルに従います。"),
      all, masteryBox,
      el("h3", {}, "基本攻撃・特殊攻撃・究極スキル"), autoBox,
      el("h3", {}, `イマジン（${cat.imagines.capacity}枠）`), imagineBox,
      others.length ? el("p", { class: "note" }, `ほかに装備しているスキル: ${others.map(skillLabel).join("・")}`) : "",
      el("p", { class: "note" }, "マスタリースキルを替えたら「ローテーション」タブで、外したスキルを押す手順を直してください（赤く出ます）。"));
  }

  // ---- ローテーション -------------------------------------------------------
  // 手順は scenarios/rotation_script.py の RotationScript（文字列と数値の配列）をそのまま編集する。
  // 表示用の文は評価（/api/build/evaluate）がサーバー側の format_step で作ったものを出す。
  const OPS = ["<", "<=", ">", ">="];

  function skillLabel(name) {
    const names = (B.catalog.rotation && B.catalog.rotation.skill_names) || {};
    const [base, refine] = String(name).split(":");
    if (base === "@imagine1") return "1つめのイマジン";
    if (base === "@imagine2") return "2つめのイマジン";
    return `${names[base] || base}${refine ? `（${refine}凸）` : ""}`;
  }

  function currentRotation() {
    const r = B.spec.rotation || B.catalog.rotation.default || { steps: [], loop_from: 0 };
    return { steps: JSON.parse(JSON.stringify(r.steps)), loop_from: r.loop_from };
  }

  function setRotation(steps, loopFrom) {
    B.spec.rotation = { steps, loop_from: Math.max(0, Math.min(loopFrom, steps.length)) };
    renderRotation();
    changed();
  }

  function rotationSkills({ imagineSlots = true } = {}) {
    const base = (n) => n.split(":")[0];
    const names = [...B.catalog.rotation.fixed_skills, ...B.spec.skills.map(base)];
    const list = [...new Set(names)].map((n) => ({ value: n, label: skillLabel(n) }));
    if (imagineSlots) list.push({ value: "@imagine1", label: "1つめのイマジン" }, { value: "@imagine2", label: "2つめのイマジン" });
    return list;
  }

  function imagineChoices() {
    const imagines = new Set(B.catalog.imagines.choices.map((c) => c.name));
    return [{ value: "@imagine1", label: "1つめのイマジン" }, { value: "@imagine2", label: "2つめのイマジン" },
      ...B.spec.skills.map((n) => n.split(":")[0]).filter((n) => imagines.has(n)).map((n) => ({ value: n, label: skillLabel(n) }))];
  }

  function defaultStep(kind) {
    const skills = rotationSkills({ imagineSlots: false });
    const first = skills.length ? skills[0].value : "";
    switch (kind) {
      case "press": case "use": return [kind, first];
      case "wait": return ["wait", first, 0];
      case "wait_seconds": return ["wait_seconds", 1];
      case "basic_cancel": return ["basic_cancel", skills.some((s) => s.value === "burning_cross") ? "burning_cross" : first];
      case "imagines": return ["imagines"];
      case "imagine": return ["imagine", "@imagine1"];
      case "if": {
        const example = B.catalog.rotation.condition_examples[0];
        return ["if", example ? JSON.parse(JSON.stringify(example.condition)) : defaultCondition("resource"), ["press", first]];
      }
      case "if_steps": {
        const example = B.catalog.rotation.condition_examples[0];
        return ["if_steps", example ? JSON.parse(JSON.stringify(example.condition)) : defaultCondition("resource"), [["press", first]]];
      }
      case "wait_until": return ["wait_until", defaultCondition("resource")];
      case "auto_assist": return ["auto_assist", (B.catalog.rotation.auto_assist_skills || []).map((s) => s.value)];
      default: return [kind];
    }
  }

  // 手順の種類を替える。スキルを選ぶ種類どうし（押す・即押し・待つ・通常攻撃キャンセル）はスキルを、
  // 条件を持つ種類どうし（条件・複数の手順の条件・条件で待つ）は条件を引き継ぐ
  const SKILL_KINDS = new Set(["press", "use", "wait", "basic_cancel"]);
  const CONDITION_KINDS = new Set(["if", "if_steps", "wait_until"]);
  function changeKind(step, kind) {
    const next = defaultStep(kind);
    if (SKILL_KINDS.has(step[0]) && SKILL_KINDS.has(kind) && typeof step[1] === "string") next[1] = step[1];
    if (CONDITION_KINDS.has(step[0]) && CONDITION_KINDS.has(kind)) next[1] = step[1];
    return next;
  }

  function defaultCondition(kind) {
    const spec = B.catalog.rotation.conditions.find((c) => c.kind === kind);
    const skill = rotationSkills({ imagineSlots: false })[0];
    const resource = B.catalog.rotation.resources.find((r) => r.name !== "hp") || B.catalog.rotation.resources[0];
    if (!spec) return [kind];
    if (BUFF_CONDITIONS.has(kind)) {
      const buffs = buffSkills();
      if (buffs.length) return [kind, buffs[0].value, ...(kind === "buff" ? [">=", 0] : [])];
    }
    if (spec.args[0] === "effect") {
      const effects = effectChoices(kind);
      const name = effects.length ? effects[0].value : "";
      return kind === "effect" ? [kind, name] : [kind, name, kind === "effect_stacks" ? ">=" : "<=", kind === "effect_stacks" ? 1 : 1.0];
    }
    const example = B.catalog.rotation.condition_examples[0];
    const simple = example ? JSON.parse(JSON.stringify(example.condition)) : ["ready", skill ? skill.value : ""];
    if (kind === "not") return ["not", simple];
    if (kind === "and" || kind === "or") return [kind, simple, defaultCondition("resource")];
    return [kind, ...spec.args.map((a) => ({
      resource: resource ? resource.name : "hp", op: ">=", number: 50, ratio: 0.5, seconds: 0, count: 1,
      skill: skill ? skill.value : "",
    }[a]))];
  }

  // 「スキルのバフ」の条件（自分のバフを持つスキルだけ選べる）
  const BUFF_CONDITIONS = new Set(["active", "buff"]);
  function buffSkills() {
    const own = new Set(B.catalog.rotation.buff_skills || []);
    return rotationSkills().filter((s) => s.value.startsWith("@") || own.has(s.value));
  }

  // 「効果」の条件の選択肢（アビリティ・心相晶などのバフ。スタック数ならスタックするものだけ）
  function effectChoices(kind) {
    return (B.catalog.rotation.effects || [])
      .filter((e) => kind !== "effect_stacks" || e.stacks)
      .map((e) => ({ value: e.name, label: e.label }));
  }

  function numberInput(value, onchange, { percent = false, step = "any", width = "80px" } = {}) {
    const input = el("input", {
      type: "number", step, value: percent ? +(Number(value) * 100).toFixed(4) : value, style: `width:${width}`,
      onchange: (e) => { const v = Number(e.target.value); onchange(percent ? v / 100 : v); },
    });
    return percent ? el("span", { class: "inline" }, input, "%") : input;
  }

  // 条件の編集（入れ子の not/and/or を含む）
  function conditionEditor(cond, onchange) {
    const cat = B.catalog.rotation;
    const known = cat.conditions.find((c) => c.kind === cond[0]);
    const box = el("span", { class: "cond" });
    const kindSelect = select(
      [...cat.conditions.map((c) => ({ value: c.kind, label: c.label })), ...(known ? [] : [{ value: cond[0], label: `${cond[0]}（ジョブ固有）` }])],
      cond[0], (v) => onchange(defaultCondition(v)));
    box.append(kindSelect);
    if (!known) {
      box.append(el("input", { value: JSON.stringify(cond.slice(1)), style: "width:160px", title: "引数（JSON）",
        onchange: (e) => { try { onchange([cond[0], ...JSON.parse(e.target.value)]); } catch (err) { note(`条件の引数が JSON ではありません: ${err.message}`, true); } } }));
      return box;
    }
    known.args.forEach((arg, i) => {
      const value = cond[i + 1];
      const set = (v) => { const next = [...cond]; next[i + 1] = v; onchange(next); };
      if (arg === "resource") box.append(select(cat.resources.map((r) => ({ value: r.name, label: r.label })), value, set));
      else if (arg === "op") box.append(select(OPS.map((o) => ({ value: o, label: o })), value, set));
      else if (arg === "skill" && BUFF_CONDITIONS.has(cond[0])) {
        const own = new Set(B.catalog.rotation.buff_skills || []);
        box.append(select(buffSkills(), value, set,
          { missing: skillLabel, missingNote: own.has(value) ? "装備していない" : "自分のバフを持たない" }));
      }
      else if (arg === "skill") box.append(select(rotationSkills(), value, set, { missing: skillLabel }));
      else if (arg === "effect") box.append(select(effectChoices(cond[0]), value, set, { missing: (v) => v, missingNote: "このジョブには無い" }));
      else if (arg === "ratio") box.append(numberInput(value, set, { percent: true }));
      else if (arg === "seconds") box.append(el("span", { class: "inline" }, numberInput(value, set, { step: "0.05" }), "秒"));
      else if (arg === "number" || arg === "count") box.append(numberInput(value, set, { step: arg === "count" ? "1" : "any" }));
      else if (arg === "condition") box.append(el("span", { class: "nested" }, "（", conditionEditor(value, set), "）"));
      else if (arg === "conditions") {
        const items = cond.slice(1);
        items.forEach((inner, j) => {
          const replaceAt = (v) => { const next = [...items]; if (v) next[j] = v; else next.splice(j, 1); onchange([cond[0], ...next]); };
          box.append(el("span", { class: "nested" }, j ? (cond[0] === "and" ? "かつ" : "または") : "", "（", conditionEditor(inner, replaceAt),
            items.length > 1 ? el("button", { class: "mini", title: "この条件を消す", onclick: () => replaceAt(null) }, "×") : "", "）"));
        });
        box.append(el("button", { class: "mini", title: "条件を足す", onclick: () => onchange([...cond, defaultCondition("resource")]) }, "＋"));
      }
    });
    return box;
  }

  // 手順1つの編集（if の中の手順にも使う。if の中では if / if_steps を選べない）
  function stepEditor(step, onchange, { nested = false } = {}) {
    const cat = B.catalog.rotation;
    const equipped = new Set(rotationSkills({ imagineSlots: false }).map((s) => s.value));
    const kinds = cat.step_kinds.filter((k) => !(nested && (k.kind === "if" || k.kind === "if_steps")) && (!k.skill || equipped.has(k.skill)));
    if (!kinds.some((k) => k.kind === step[0])) {
      const known = cat.step_kinds.find((k) => k.kind === step[0]);
      kinds.push({ kind: step[0], label: known ? known.label : step[0] });
    }
    const box = el("span", { class: "step-edit" });
    box.append(select(kinds.map((k) => ({ value: k.kind, label: k.label })), step[0], (v) => onchange(changeKind(step, v))));
    const set = (i, v) => { const next = [...step]; next[i] = v; onchange(next); };
    switch (step[0]) {
      case "press": case "use":
        box.append(select(rotationSkills({ imagineSlots: false }), step[1], (v) => set(1, v), { missing: skillLabel }));
        break;
      case "wait":
        box.append(select(rotationSkills({ imagineSlots: false }), step[1], (v) => set(1, v), { missing: skillLabel }),
          el("span", { class: "inline" }, "の残りが", numberInput(step[2], (v) => set(2, v), { step: "0.05", width: "70px" }), "秒以下になるまで"));
        break;
      case "wait_seconds":
        // 何も押さずに秒数だけ待つ（前の手を押した時点から数える。押しているラッシュは続く）
        box.append(el("span", { class: "inline", title: "前の手を押した時点から数える（発動中も数える）。直前に押したラッシュは押しっぱなしのまま続く" },
          numberInput(step[1], (v) => set(1, v), { step: "0.05", width: "70px" }), "秒待つ"));
        break;
      case "imagine":
        box.append(select(imagineChoices(), step[1], (v) => set(1, v), { missing: skillLabel }));
        break;
      case "basic_cancel":
        // 通常攻撃を押してすぐ（中止できるようになったら）このスキルを押す。秒は通常攻撃から少なくともあける間（0＝最短）
        box.append(select(rotationSkills({ imagineSlots: false }), step[1], (v) => set(1, v), { missing: skillLabel }),
          el("span", { class: "inline", title: "通常攻撃を押してからスキルを押すまでに少なくともあける秒（0 なら中止できるようになった時点）" },
            "を、通常攻撃から", numberInput(step.length > 2 ? step[2] : 0, (v) => onchange(v ? ["basic_cancel", step[1], v] : ["basic_cancel", step[1]]), { step: "0.01", width: "70px" }), "秒以上あけて押す"));
        break;
      case "if":
        box.append(el("span", { class: "nested" }, "条件", conditionEditor(step[1], (v) => set(1, v))),
          el("span", { class: "nested" }, "なら", stepEditor(step[2], (v) => set(2, v), { nested: true })));
        break;
      case "if_steps": {
        // 条件が真のときだけ、中の手順をまとめて行う（最適化はこの手順を作らない）
        const inners = step[2] || [];
        const setInner = (j, v) => { const next = [...inners]; if (v) next[j] = v; else next.splice(j, 1); set(2, next); };
        const list = el("span", { class: "nested" }, "なら");
        inners.forEach((inner, j) => {
          list.append(el("span", { class: "nested" }, j ? "→" : "", stepEditor(inner, (v) => setInner(j, v), { nested: true }),
            inners.length > 1 ? el("button", { class: "mini", title: "この手順を消す", onclick: () => setInner(j, null) }, "×") : ""));
        });
        list.append(el("button", { class: "mini", title: "手順を足す", onclick: () => set(2, [...inners, defaultStep("press")]) }, "＋"));
        box.append(el("span", { class: "nested" }, "条件", conditionEditor(step[1], (v) => set(1, v))), list);
        break;
      }
      case "wait_until":
        box.append(el("span", { class: "nested" }, conditionEditor(step[1], (v) => set(1, v)), "まで"));
        break;
      case "auto_assist": {
        // 有効にするスキル（ゲームの事前設定）。1つも選ばなければオフ。優先順位はゲームのもの（scenarios/formless_auto_assist.py）
        const on = new Set(step[1] || []);
        const all = cat.auto_assist_skills || [];
        const group = el("span", { class: "inline", title: "チェックしたスキルを優先順位に従って自動で使う。1つも選ばなければオートアシストをオフにする" },
          on.size ? "オン:" : "オフ");
        all.forEach((s) => {
          const box2 = el("input", { type: "checkbox", onchange: (e) => {
            const next = new Set(on);
            if (e.target.checked) next.add(s.value); else next.delete(s.value);
            onchange(["auto_assist", all.map((x) => x.value).filter((v) => next.has(v))]);
          } });
          box2.checked = on.has(s.value);
          group.append(el("label", { class: "inline" }, box2, s.label));
        });
        group.append(
          el("button", { class: "mini", title: "すべて有効にする", onclick: () => onchange(["auto_assist", all.map((x) => x.value)]) }, "全部"),
          el("button", { class: "mini", title: "オートアシストをオフにする", onclick: () => onchange(["auto_assist", []]) }, "オフ"));
        box.append(group);
        break;
      }
      default:
        if (step.length > 1) {
          box.append(el("input", { value: JSON.stringify(step.slice(1)), style: "width:160px", title: "引数（JSON）",
            onchange: (e) => { try { onchange([step[0], ...JSON.parse(e.target.value)]); } catch (err) { note(err.message, true); } } }));
        }
    }
    return box;
  }

  function renderRotation() {
    const box = $("b-tab-rotation");
    if (!box || !B.catalog) return;
    const cat = B.catalog.rotation;
    const { steps, loop_from: loopFrom } = currentRotation();
    const write = (next, loop = loopFrom) => setRotation(next, loop);
    const deadKey = JSON.stringify({ steps, loopFrom, skills: B.spec.skills });
    const dead = B.deadSteps && B.deadSteps.key === deadKey ? new Set(B.deadSteps.indices) : null;

    // 装備していないスキルに頼る手順は選択肢に出さない（ラースアクスの続きの段など）
    const equipped = new Set(rotationSkills({ imagineSlots: false }).map((s) => s.value));
    const usable = (skills) => skills.every((n) => n.startsWith("@") || equipped.has(n));
    const quick = select(cat.moves.map((m, i) => ({ value: i, label: m.text, skills: m.skills || [] }))
      .filter((m) => usable(m.skills)), null, (v) => {
      if (v === null) return;
      write([...steps, ...JSON.parse(JSON.stringify(cat.moves[Number(v)].steps))]);
    }, { empty: "よく使う手順を末尾に足す…" });
    const addKind = select(cat.step_kinds.filter((k) => !k.skill || equipped.has(k.skill))
      .map((k) => ({ value: k.kind, label: k.label })), null,
      (v) => { if (v) write([...steps, defaultStep(v)]); }, { empty: "手順を末尾に足す…" });
    // 周回の先頭（何番目の手順から繰り返すか）。最後の手順の後ろ＝周回なし（開幕だけ）も選べる
    const loopSelect = select(
      [...steps.map((s, i) => ({ value: i, label: `${i + 1}番目から周回` })),
        { value: steps.length, label: "周回なし（最後まで開幕）" }],
      Math.min(loopFrom, steps.length), (v) => { if (v !== null) write(steps, Number(v)); });
    loopSelect.title = "周回の先頭（これより前が開幕）";
    const bar = el("div", { class: "build-bar" }, addKind, quick,
      el("label", { class: "inline" }, el("span", {}, "周回の先頭"), loopSelect),
      el("span", { class: "spacer" }),
      el("button", { onclick: () => { if (confirm("テンプレートの既定のローテーションに戻しますか？")) { B.spec.rotation = null; renderRotation(); changed(); } } }, "既定に戻す"),
      el("button", { onclick: () => { B.rotationJson = !B.rotationJson; renderRotation(); } }, B.rotationJson ? "一覧で編集" : "JSONで編集"));

    const parts = [bar, el("p", { class: "note" },
      "上から順に実行します。「ここから周回」より前が開幕で、後ろは戦闘が終わるまで繰り返します。「押す」はリキャストが明けるまで待ってから押し、「即押し」は使えなければ飛ばします。秒数は画面に表示される残りリキャストで判定します。")];
    parts.push(el("p", { id: "rotation-error", class: "error hidden" }));

    if (B.rotationJson) {
      const area = el("textarea", { class: "mono rotation-json", rows: "24", spellcheck: "false" },
        JSON.stringify({ steps, loop_from: loopFrom }, null, 1).replace(/\[\n\s+/g, "[").replace(/\n\s+\]/g, "]").replace(/",\n\s+/g, "\", "));
      parts.push(area, el("button", { onclick: () => {
        try {
          const data = JSON.parse(area.value);
          if (!Array.isArray(data.steps)) throw new Error("steps が配列ではありません");
          write(data.steps, Number(data.loop_from) || 0);
          note("ローテーションを JSON から読み込みました");
        } catch (err) { note(`JSON を読めません: ${err.message}`, true); }
      } }, "JSON を反映する"));
      box.replaceChildren(...parts);
      updateRotationStatus();
      return;
    }

    const list = el("ol", { class: "rotation-list" });
    // 「ここから周回」の印。↑↓で印そのものを1手ずつ動かす（手順は動かさない）
    const loopMarker = (text) => el("li", { class: "loop-marker", "data-loop": "" },
      el("span", { class: "grip", title: "ドラッグで周回の先頭を動かす" }, "⠿"),
      el("button", { class: "mini", title: "周回の先頭を1つ上の手順にする（開幕を1手減らす）", disabled: loopFrom <= 0 ? "" : null, onclick: () => write(steps, loopFrom - 1) }, "↑"),
      el("span", {}, text),
      el("button", { class: "mini", title: "周回の先頭を1つ下の手順にする（開幕を1手増やす）", disabled: loopFrom >= steps.length ? "" : null, onclick: () => write(steps, loopFrom + 1) }, "↓"));
    steps.forEach((step, i) => {
      if (i === loopFrom) list.append(loopMarker("── ここから周回 ──"));
      const replaceStep = (v) => { const next = [...steps]; next[i] = v; write(next); };
      const move = (d) => {
        const j = i + d;
        if (j < 0 || j >= steps.length) return;
        const next = [...steps];
        [next[i], next[j]] = [next[j], next[i]];
        write(next);
      };
      const actions = el("span", { class: "row-actions" },
        el("button", { class: "mini", title: "上へ", onclick: () => move(-1) }, "↑"),
        el("button", { class: "mini", title: "下へ", onclick: () => move(1) }, "↓"),
        el("button", { class: "mini", title: "下に複製", onclick: () => { const next = [...steps]; next.splice(i + 1, 0, JSON.parse(JSON.stringify(step))); write(next, i < loopFrom ? loopFrom + 1 : loopFrom); } }, "複製"),
        el("button", { class: "mini", title: "ここから周回にする", onclick: () => write(steps, i) }, "周回の先頭"),
        el("button", { class: "mini danger", title: "消す", onclick: () => { const next = [...steps]; next.splice(i, 1); write(next, i < loopFrom ? loopFrom - 1 : loopFrom); } }, "×"));
      const badges = el("span", { class: "badges" });
      if (dead && dead.has(i)) badges.append(el("span", { class: "badge-dead", title: "直近のシミュレーションの最初の数本で一度も出なかった手（リキャスト中・コスト不足など）" }, "一度も出ない"));
      // 文で読める説明は、条件のある手順とジョブ固有の手順だけに出す（ほかは選んだものそのまま）
      const showText = ["if", "if_steps", "wait_until"].includes(step[0]) || !["press", "use", "wait", "wait_seconds", "imagines", "imagine", "basic_cancel"].includes(step[0]);
      list.append(el("li", { class: "rotation-row", "data-index": String(i) },
        el("div", { class: "row-head" }, el("span", { class: "grip", title: "ドラッグで移動" }, "⠿"), el("span", { class: "row-no" }, String(i + 1)), stepEditor(step, replaceStep), actions),
        el("div", { class: "row-text note" }, el("span", { "data-step-text": String(i), class: showText ? "" : "hidden" }, ""), badges)));
    });
    if (loopFrom >= steps.length) list.append(loopMarker("── ここから周回（手順なし） ──"));
    setupRotationDrag(list, steps, loopFrom, write);
    parts.push(list);
    parts.push(el("details", { class: "allies-help" }, el("summary", {}, "条件の例（最適化が付けてみる条件）"),
      el("ul", {}, ...cat.condition_examples.map((c) => el("li", {}, el("code", {}, JSON.stringify(c.condition)), ` ${c.text}`)))));
    box.replaceChildren(...parts);
    updateRotationStatus();
  }

  // 手順と「ここから周回」の印をドラッグで並べ替える。印も1つの行として並びに入れるので、
  // 印をまたいで動かした手順は開幕と周回の間を移る
  function setupRotationDrag(list, steps, loopFrom, write) {
    const rows = [...list.children];
    const keys = rows.map((li) => ("loop" in li.dataset ? "loop" : Number(li.dataset.index)));
    rows.forEach((li, from) => {
      window.ResoSim.makeDraggable(li.querySelector(".grip"), {
        onStart: () => li.classList.add("drag-source"),
        onEnd: () => li.classList.remove("drag-source"),
        // 行き先は「何番目の行の前に入れるか」（0〜行数）。元の場所のままなら null
        find: (x, y) => {
          const box = list.getBoundingClientRect();
          if (x < box.left - 40 || x > box.right + 40) return null;
          let at = rows.findIndex((row) => { const r = row.getBoundingClientRect(); return y < r.top + r.height / 2; });
          if (at < 0) at = rows.length;
          return at === from || at === from + 1 ? null : at;
        },
        show: (at) => rows.forEach((row, i) => {
          row.classList.toggle("drop-before", at === i);
          row.classList.toggle("drop-after", at === rows.length && i === rows.length - 1);
        }),
        onDrop: (at) => {
          const order = [...keys];
          const [moved] = order.splice(from, 1);
          order.splice(at > from ? at - 1 : at, 0, moved);
          write(order.filter((k) => k !== "loop").map((k) => steps[k]), order.indexOf("loop"));
        },
      });
    });
  }

  // 評価が返った後、各手順の表示文と、装備していないスキルの印を入れる
  function updateRotationStatus() {
    const ev = B.evaluation;
    const err = $("rotation-error");
    if (!ev || !ev.rotation) {
      if (err) err.classList.add("hidden");
      return;
    }
    const missing = ev.rotation.steps.map((s) => s.missing);
    if (err) {
      const messages = [];
      if (ev.rotation.error) messages.push(ev.rotation.error);
      missing.forEach((m, i) => { if (m.length) messages.push(`${i + 1}番目（${ev.rotation.steps[i].text}）: 装備していないスキル（${m.map(skillLabel).join("・")}）に触れています`); });
      err.textContent = messages.join("\n");
      err.classList.toggle("hidden", !messages.length);
    }
    document.querySelectorAll("[data-step-text]").forEach((span) => {
      const i = Number(span.dataset.stepText);
      const info = ev.rotation.steps[i];
      span.textContent = info ? info.text : "";
      const row = span.closest(".rotation-row");
      if (row) row.classList.toggle("bad", Boolean(info && info.missing.length));
    });
  }

  // ---- 基礎値（キャラクターのレベルなどで決まる値。まだモデルに無いので入力する）-------------------
  function overrideValue(key) {
    const found = (B.spec.stat_overrides || []).find((o) => o[0] === key);
    return found ? found[1] : null;
  }

  function setOverride(key, value) {
    const rest = (B.spec.stat_overrides || []).filter((o) => o[0] !== key);
    B.spec.stat_overrides = value === null ? rest : [...rest, [key, value]];
    renderMisc();
    changed();
  }

  async function fitBaseStat(key, target) {
    try {
      const r = await api("/api/build/fit", { method: "POST", body: { spec: B.spec, key, target } });
      B.spec = r.spec;
      renderMisc();
      changed();
      note(`表示値 ${Math.round(r.display).toLocaleString()} になる基礎値 ${r.value.toLocaleString()} にしました`);
    } catch (error) {
      note(error.message, true);
    }
  }

  function baseStatSection() {
    const rows = B.catalog.base_stats.map((row) => {
      const value = overrideValue(row.key);
      const current = value ?? row.default;
      const target = el("input", { type: "number", placeholder: "ゲームの表示値", style: "width:120px" });
      return el("tr", {},
        el("th", {}, row.label, el("div", { class: "note" }, row.note)),
        el("td", {}, numberInput(current, (v) => setOverride(row.key, v), { step: "1", width: "100px" }),
          value !== null ? el("button", { class: "mini", title: `既定値 ${row.default} に戻す`, onclick: () => setOverride(row.key, null) }, "既定") : ""),
        el("td", { class: "num" }, el("span", { "data-base-display": row.key }, "…")),
        el("td", {}, row.key === "stamina_max" ? "" : el("span", { class: "inline" }, target,
          el("button", { class: "mini", onclick: () => { if (target.value) fitBaseStat(row.key, Number(target.value)); } }, "に合わせる"))));
    });
    return el("div", {},
      el("h3", {}, "基礎値（キャラクターのレベルなどで決まる値）"),
      el("p", { class: "note" }, "まだシミュレーターで計算していないので入力します。右の欄にゲームのステータス画面の値を入れると、そうなる基礎値を逆算します（装備やアビリティの分を引いた値になります）。"),
      el("table", { class: "stats base-stats" },
        el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", {}, "基礎値"), el("th", { class: "num" }, "今の表示値"), el("th", {}, "表示値から逆算"))),
        el("tbody", {}, ...rows)));
  }

  function updateBaseStatus() {
    const ev = B.evaluation;
    document.querySelectorAll("[data-base-display]").forEach((span) => {
      const v = ev && ev.base_stats ? ev.base_stats[span.dataset.baseDisplay] : null;
      span.textContent = v === null || v === undefined ? "—" : Math.round(v).toLocaleString();
    });
  }

  // ---- アビリティツリー ------------------------------------------------------
  const STAT_GLYPH = { endurance: "耐", strength: "筋", intellect: "知", agility: "敏", atk_fire_element: "火", atk_ice_element: "氷" };

  function abilityModel() {
    const tree = B.catalog.abilities;
    const byId = Object.fromEntries(tree.nodes.map((n) => [n.id, n]));
    const parents = {};
    for (const n of tree.nodes) for (const c of n.children) (parents[c] = parents[c] || []).push(n.id);
    return { tree, byId, parents };
  }

  function abilityPoints(selected, model) {
    const first = [...selected].filter((id) => model.byId[id] && model.byId[id].section === "first").length;
    return { first: first + model.tree.fixed_points, total: selected.size + model.tree.fixed_points };
  }

  // そのノードへの最短の道（まだ選んでいないノードの並び）。選んだノードか根から始める
  function pathTo(id, selected, model) {
    const roots = new Set(model.tree.roots);
    const queue = [[id]];
    const seen = new Set([id]);
    while (queue.length) {
      const path = queue.shift();
      const head = path[0];
      if (selected.has(head)) return path.slice(1);
      if (roots.has(head)) return path;
      for (const p of model.parents[head] || []) {
        if (seen.has(p)) continue;
        seen.add(p);
        queue.push([p, ...path]);
      }
    }
    return null;
  }

  // 選んだノードから外したとき、根からつながらなくなったものも外す
  function prune(selected, model) {
    const reach = new Set();
    const stack = model.tree.roots.filter((r) => selected.has(r));
    while (stack.length) {
      const id = stack.pop();
      if (reach.has(id)) continue;
      reach.add(id);
      for (const c of model.byId[id].children) if (selected.has(c)) stack.push(c);
    }
    return reach;
  }

  function toggleAbility(id) {
    const model = abilityModel();
    let selected = new Set(B.spec.abilities);
    B.abilityFocus = id;
    if (selected.has(id)) {
      selected.delete(id);
      selected = prune(selected, model);
    } else {
      const path = pathTo(id, selected, model);
      if (!path) return renderAbilities();
      const next = new Set([...selected, ...path]);
      const points = abilityPoints(next, model);
      const limit = model.tree.point_limit;
      if (limit != null && points.total > limit) {
        note(`ポイントが足りません（${points.total}/${limit}）。先にほかのノードを外してください`, true);
        return renderAbilities();
      }
      const unlock = model.tree.second_half_unlock;
      if (unlock != null && path.some((n) => model.byId[n].section !== "first") && abilityPoints(next, model).first < unlock) {
        note(`後半は前半で ${unlock} ポイント使うと解放されます（今 ${abilityPoints(selected, model).first}）`, true);
        return renderAbilities();
      }
      selected = next;
      note("");
    }
    B.spec.abilities = [...selected].sort();
    renderAbilities();
    changed();
  }

  function renderAbilities() {
    const model = abilityModel();
    const { tree, byId } = model;
    const selected = new Set(B.spec.abilities);
    const points = abilityPoints(selected, model);
    const W = Math.max(800, 112 + 96 * tree.columns), maxY = Math.max(...tree.nodes.map((n) => n.y)) + 80;
    const X = (col) => 112 + 96 * col;
    const root = svg("svg", { viewBox: `0 0 ${W} ${maxY}`, class: "ability-tree", role: "img", "aria-label": "アビリティツリー" });
    root.append(svg("defs", {},
      svg("radialGradient", { id: "tree-bg", cx: "50%", cy: "30%", r: "80%" },
        svg("stop", { offset: "0%", "stop-color": "#8a2f22" }), svg("stop", { offset: "100%", "stop-color": "#2a0d0a" })),
      svg("filter", { id: "glow" }, svg("feGaussianBlur", { stdDeviation: "4", result: "b" }),
        svg("feMerge", {}, svg("feMergeNode", { in: "b" }), svg("feMergeNode", { in: "SourceGraphic" })))));
    root.append(svg("rect", { width: W, height: maxY, fill: "url(#tree-bg)" }));
    // 紋章
    const [ex, ey] = tree.emblem;
    const hex = [0, 1, 2, 3, 4, 5].map((i) => { const a = Math.PI / 3 * i + Math.PI / 6; return `${X(ex) + 30 * Math.cos(a)},${ey + 30 * Math.sin(a)}`; }).join(" ");
    root.append(svg("polygon", { points: hex, class: "emblem" }));
    root.append(svg("text", { x: X(ex), y: ey + 5, class: "emblem-text" }, "炎"));
    // 前半・後半の境
    if (tree.half_markers.length) {
      const y = (tree.half_markers[1][1] + 840) / 2 + 10;
      root.append(svg("line", { x1: 20, x2: W - 20, y1: y, y2: y, class: "half-line" }));
      root.append(svg("text", { x: 24, y: y - 6, class: "half-label" }, `後半（前半で${tree.second_half_unlock}pt）`));
    }
    // 線
    for (const n of tree.nodes) {
      for (const c of n.children) {
        const child = byId[c];
        const lit = selected.has(n.id) && selected.has(c);
        root.append(svg("line", { x1: X(n.x), y1: n.y, x2: X(child.x), y2: child.y, class: lit ? "link lit" : "link" }));
      }
    }
    for (const r of tree.roots) {
      root.append(svg("line", { x1: X(ex), y1: ey + 28, x2: X(byId[r].x), y2: byId[r].y, class: selected.has(r) ? "link lit" : "link" }));
    }
    // ノード
    for (const n of tree.nodes) {
      const on = selected.has(n.id);
      const reachable = on || tree.roots.includes(n.id) || (model.parents[n.id] || []).some((p) => selected.has(p));
      const r = n.stat ? 15 : 24;
      const g = svg("g", {
        class: `node ${on ? "on" : ""} ${reachable ? "" : "locked"} ${n.stat ? "stat" : "named"} ${B.abilityFocus === n.id ? "focus" : ""}`,
        transform: `translate(${X(n.x)},${n.y})`, tabindex: "0",
        onclick: () => toggleAbility(n.id),
        onmouseenter: () => showAbility(n.id),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleAbility(n.id); } },
      }, svg("title", {}, `${n.display_name}\n${n.description}`));
      g.append(svg("circle", { r: r + 4, class: "ring" }));
      g.append(svg("circle", { r, class: "disc", filter: on && !n.stat ? "url(#glow)" : "" }));
      if (n.stat) {
        g.append(svg("text", { y: 5, class: "glyph" }, STAT_GLYPH[n.stat] || n.display_name[0]));
      } else {
        g.append(svg("text", { y: 5, class: "glyph big" }, n.display_name.replace(/[［\[].*$/, "").slice(0, 2)));
        g.append(svg("text", { y: r + 16, class: "caption" }, n.display_name));
      }
      root.append(g);
    }
    const counter = el("div", { class: "tree-counter" },
      el("span", { class: "chip" }, `ポイント ${points.total}/${tree.point_limit ?? "∞"}`),
      el("span", { class: "chip" }, `前半 ${points.first}`),
      tree.fixed_points ? el("span", { class: "note" }, `（共通アビリティと型の${tree.fixed_points}ptを含む）`) : "",
      tree.from_game ? el("span", { class: "note" }, "配置はゲーム内のアビリティ画面と同じ") : el("span", { class: "note" }, "配置は仮（ゲーム画面は未確認）"));
    const detail = el("div", { id: "ability-detail", class: "detail" });
    $("b-tab-abilities").replaceChildren(counter,
      el("div", { class: "tree-layout" }, el("div", { class: "tree-wrap" }, root), detail),
      el("p", { class: "note" }, "ノードを押すと取る／外す（親が選ばれていなければ最短の道も一緒に取る。外すとつながらなくなった先も外れる）。"));
    showAbility(B.abilityFocus);
  }

  function showAbility(id) {
    const detail = $("ability-detail");
    if (!detail) return;
    const n = id && abilityModel().byId[id];
    if (!n) { detail.replaceChildren(el("p", { class: "note" }, "ノードにカーソルを合わせると効果が出ます。")); return; }
    detail.replaceChildren(el("h3", {}, n.display_name),
      el("p", { class: "note" }, n.section === "first" ? "前半" : "後半"),
      el("p", {}, n.description || "（説明なし）"));
  }

  // ---- 心相儀・映痕 ---------------------------------------------------------
  function currentPattern() {
    return B.catalog.patterns.find((p) => p.template === B.spec.template) || null;
  }

  function factorInfo(name) {
    return B.catalog.factors.find((f) => f.name === name);
  }

  // 心相晶のレベル（S4。null ならすべて解放）
  function oathLevel() { return B.spec.oath_level ?? null; }
  // 外したノード（固有効果 "core"・精錬 "refinement"）。精錬は親ノードなので、外すとそれより後の段へ進めない
  function removedNodes() { return B.spec.removed_nodes || []; }
  function isRemoved(step) { return removedNodes().includes(step); }
  function gateLevel() {
    const pattern = currentPattern();
    const info = pattern && pattern.steps && pattern.steps.refinement;
    return info && isRemoved("refinement") ? (info.unlock_level || 0) - 1 : null;
  }
  function levelLocked(unlock) { const level = oathLevel(); return level !== null && (unlock || 0) > level; }
  function isLocked(unlock) { const gate = gateLevel(); return levelLocked(unlock) || (gate !== null && (unlock || 0) > gate); }
  function lockText(unlock) {
    if (levelLocked(unlock)) return `心相晶 Lv${unlock} で解放（今は Lv${oathLevel()}）`;
    return "精錬を外しているので進めません";
  }
  // 解放されていない段の円の中の文字
  function lockGlyph(unlock) { return levelLocked(unlock) ? `Lv${unlock}` : "—"; }
  // 分岐の選択（null＝選ばない。骨格の無い S3 の心相儀は従来どおり未記入を 0 とみなす）
  function branchChoice(branch, pattern) {
    const value = B.spec.factor_selections[branch.index];
    if (value === undefined) return pattern && pattern.leveled ? null : 0;
    return value;
  }

  // 因子の枠（骨格の段）に、装備している因子を種類ごとに順に割り当てる。解放されていない枠（locked）・
  // 選んでいない分岐C の枠（off）には割り当てない
  function factorSlots(pattern) {
    const cBranch = pattern.branches.find((b) => b.step === "c");
    const cChoice = branchChoice(cBranch, pattern);
    const unlock = (step) => (pattern.steps[step] || {}).unlock_level || 0;
    const slots = [
      { step: "sixth_sense_1", type: "JOB", unlock: unlock("sixth_sense_1") },
      { step: "stasis", type: "STASIS", unlock: unlock("stasis") },
      { step: "c", type: cChoice === 1 ? "JOB" : "SINGULARITY", unlock: cBranch.unlock_level || 0, off: cChoice === null },
      { step: "job_stasis", type: "JOB_STASIS", unlock: unlock("job_stasis") },
      { step: "sixth_sense_2", type: "JOB", unlock: unlock("sixth_sense_2") },
    ];
    for (const slot of slots) slot.locked = isLocked(slot.unlock);
    const queues = {};
    B.spec.factors.forEach((name, index) => {
      const f = factorInfo(name);
      const type = f ? f.type : "?";
      (queues[type] = queues[type] || []).push(index);
    });
    for (const type of ["JOB", "STASIS", "SINGULARITY", "JOB_STASIS"]) {
      const order = slots.filter((s) => s.type === type && !s.locked && !s.off);
      // 第六感は 1つめ→2つめ→分岐C の順に埋める
      if (type === "JOB") order.sort((a, b) => ["sixth_sense_1", "sixth_sense_2", "c"].indexOf(a.step) - ["sixth_sense_1", "sixth_sense_2", "c"].indexOf(b.step));
      order.forEach((slot) => { slot.index = (queues[type] || []).shift(); });
    }
    return slots;
  }

  function setFactor(slot, name) {
    const factors = [...B.spec.factors];
    if (slot.index !== undefined) {
      if (name) factors[slot.index] = name; else factors.splice(slot.index, 1);
    } else if (name) {
      factors.push(name);
    }
    B.spec.factors = factors;
    renderPsychoscope();
    changed();
  }

  function setBranch(branch, choice) {
    const pattern = currentPattern();
    const selections = [...B.spec.factor_selections];
    while (selections.length <= branch.index) selections.push(pattern && pattern.leveled ? null : 0);
    selections[branch.index] = choice;
    B.spec.factor_selections = selections;
    // 分岐C を替えたら（選ばないにしたら）、その枠の因子（特異点⇔第六感）は合わなくなるので外す
    if (branch.step === "c") {
      const want = choice === 0 ? "SINGULARITY" : "JOB";
      const slots = factorSlots(pattern);
      const counts = {};
      for (const s of slots) if (!s.locked && !s.off) counts[s.type] = (counts[s.type] || 0) + 1;
      const kept = [];
      const used = {};
      for (const name of B.spec.factors) {
        const t = (factorInfo(name) || {}).type;
        used[t] = (used[t] || 0) + 1;
        if (used[t] <= (counts[t] || 0)) kept.push(name);
      }
      B.spec.factors = kept;
      void want;
    }
    renderPsychoscope();
    changed();
  }

  async function changeOathLevel(value) {
    const level = value === "" || value === null ? null : Number(value);
    try {
      const data = await api("/api/build/oath_level", { method: "POST", body: { spec: B.spec, level } });
      B.spec = data.spec;
      renderPsychoscope();
      changed();
    } catch (error) {
      note(error.message, true);
      renderPsychoscope();
    }
  }

  async function changeRemovedNodes(removed) {
    try {
      const data = await api("/api/build/removed_nodes", { method: "POST", body: { spec: B.spec, removed } });
      B.spec = data.spec;
      renderPsychoscope();
      changed();
    } catch (error) {
      note(error.message, true);
      renderPsychoscope();
    }
  }

  function removedNodesControl(pattern) {
    const labels = { core: "固有効果", refinement: "精錬" };
    const titles = {
      core: "固有効果を外す（ほかの段はそのまま）",
      refinement: "精錬ノード（精錬攻撃力+15%）を外す。精錬は親ノードなので、それより後の段（分岐C 以降）にも進めなくなります",
    };
    return el("span", { class: "inline", title: "ゲームの「心相晶を無効」は、両方を外して分岐を選ばず・因子と映痕を外したものと同じです（心相晶のレベルの耐久力・祈り強度は残ります）" },
      el("span", {}, "外す"),
      ...(pattern.removable || []).map((key) => {
        const box = el("input", { type: "checkbox" });
        box.checked = isRemoved(key);
        box.addEventListener("change", () => {
          const set = new Set(removedNodes());
          if (box.checked) set.add(key); else set.delete(key);
          changeRemovedNodes(pattern.removable.filter((k) => set.has(k)));
        });
        return el("label", { class: "inline", title: titles[key] || "" }, box, el("span", {}, labels[key] || key));
      }));
  }

  function oathLevelControl() {
    const max = B.catalog.oath_layout.max_level || 100;
    const input = el("input", { type: "number", min: 1, max, step: 1, placeholder: "指定なし", value: oathLevel() ?? "", style: "width:80px" });
    input.addEventListener("change", () => changeOathLevel(input.value.trim()));
    return el("label", { class: "inline", title: "心相晶のレベル。耐久力（Lv30まで1つにつき+100）と祈り強度（Lv30まで+20、以後+10）を足し、解放されていない段を使えなくします。空ならすべて解放・加算なし" },
      el("span", {}, "心相晶 Lv"), input);
  }

  async function changePattern(patternId) {
    try {
      const data = await api("/api/build/pattern", { method: "POST", body: { spec: B.spec, pattern: patternId } });
      B.spec = data.spec;
      B.oathFocus = null;
      renderPsychoscope();
      changed();
    } catch (error) {
      note(error.message, true);
    }
  }

  const TYPE_COLOR = { JOB: "#e2603a", STASIS: "#d9e4ff", JOB_STASIS: "#b8a38a", SINGULARITY: "#b062d6" };

  function renderPsychoscope() {
    const pattern = currentPattern();
    const box = $("b-tab-psychoscope");
    const patternSelect = select(B.catalog.patterns.map((p) => ({ value: p.id, label: p.display_name })),
      pattern && pattern.id, (v) => changePattern(v));
    const head = el("div", { class: "build-bar" }, el("label", { class: "inline" }, el("span", {}, "心相投影"), patternSelect),
      B.catalog.battle.uses_season_strength ? oathLevelControl() : "",
      pattern && pattern.oath && (pattern.removable || []).length ? removedNodesControl(pattern) : "",
      el("span", { class: "note" }, "替えると分岐は今の因子がいちばん多く収まる組になります"));
    if (!pattern) { box.replaceChildren(head, el("p", { class: "note" }, "心相儀がありません")); return; }
    if (!pattern.oath) { box.replaceChildren(head, renderGenericPattern(pattern)); return; }

    const layout = B.catalog.oath_layout;
    const at = {};
    for (const s of layout.steps) if (s.at) at[s.step] = s.at;
    const slots = factorSlots(pattern);
    const slotByStep = Object.fromEntries(slots.map((s) => [s.step, s]));
    if (B.catalog.imprints.length) {
      for (const f of placeImprints().factors.filter((x) => x.step)) {
        slotByStep[f.step].imprints = `${f.cells.filter((x) => x.index !== null).length}/${f.cells.length}`;
      }
    }
    const root = svg("svg", { viewBox: "400 140 920 850", class: "oath", role: "img", "aria-label": "祈願心相晶" });
    root.append(svg("defs", {},
      svg("linearGradient", { id: "oath-bg", x1: "0", y1: "0", x2: "1", y2: "1" },
        svg("stop", { offset: "0%", "stop-color": "#2b3f8f" }), svg("stop", { offset: "100%", "stop-color": "#7c88c8" }))));
    root.append(svg("rect", { x: 400, y: 140, width: 920, height: 850, fill: "url(#oath-bg)" }));
    // 線
    for (const [a, b] of layout.links) {
      root.append(svg("line", { x1: at[a][0], y1: at[a][1], x2: at[b][0], y2: at[b][1], class: "oath-link" }));
    }
    const branches = Object.fromEntries(pattern.branches.map((b) => [b.step, b]));
    // 投影によって選択肢の位置が既定と違う分岐がある（layouts.py の OATH_OPTION_OVERRIDES）
    const optionsOf = (step) => (pattern.option_positions || {})[step.step] || step.options;
    for (const step of layout.steps.filter((s) => s.options)) {
      const anchor = at[layout.anchors[step.step]];
      const branch = branches[step.step];
      const choice = branch ? branchChoice(branch, pattern) : null;
      optionsOf(step).forEach((pos, i) => {
        if (branch && i >= branch.options.length) return;
        if (!branch && i >= 2) return;
        root.append(svg("line", { x1: anchor[0], y1: anchor[1], x2: pos[0], y2: pos[1], class: `oath-link ${choice === i ? "lit" : ""}` }));
        if (step.step === "e") root.append(svg("line", { x1: pos[0], y1: pos[1], x2: at.capstone[0], y2: at.capstone[1], class: `oath-link ${choice === i ? "lit" : ""}` }));
      });
    }
    const focus = (f) => { B.oathFocus = f; renderPsychoscope(); };
    const isFocus = (step, option) => B.oathFocus && B.oathFocus.step === step && B.oathFocus.option === option;
    // 固定のノード
    const eBranch = branches.e;
    const fixedNode = (step, r, cls, label) => {
      const [x, y] = at[step];
      const info = pattern.steps[step];
      const removed = isRemoved(step);
      const locked = !removed && isLocked(info.unlock_level);
      // 最終ノードは分岐E を選んだ先にある
      const off = removed || (!locked && step === "capstone" && eBranch && branchChoice(eBranch, pattern) === null);
      const state = removed ? "\n外しています" : locked ? `\n${lockText(info.unlock_level)}` : off ? "\n分岐E を選ばないと効きません" : "";
      const g = svg("g", { class: `oath-node ${cls} ${locked ? "locked" : off ? "off" : ""} ${isFocus(step, null) ? "focus" : ""}`, transform: `translate(${x},${y})`, tabindex: "0",
        onclick: () => focus({ step, option: null }) }, svg("title", {}, `${info.display_name}\n${info.description}${state}`));
      g.append(svg("circle", { r }));
      g.append(svg("text", { y: 5, class: "oath-glyph" }, removed ? "外" : locked ? lockGlyph(info.unlock_level) : label));
      g.append(svg("text", { y: r + 18, class: "oath-caption" }, info.display_name));
      root.append(g);
    };
    fixedNode("core", 62, "core", pattern.steps.core.display_name.slice(0, 4));
    fixedNode("refinement", 28, "anchor", "精");
    fixedNode("capstone", 30, "anchor capstone", "終");
    // 因子の枠
    for (const slot of slots.filter((s) => s.step !== "c")) {
      const [x, y] = at[slot.step];
      root.append(factorNode(slot, x, y, 44, isFocus(slot.step, null), () => focus({ step: slot.step, option: null })));
    }
    // 分岐
    for (const step of layout.steps.filter((s) => s.options)) {
      const branch = branches[step.step];
      if (!branch) {
        // 効かない分岐（被弾・回復・防御だけ）は載せていない
        optionsOf(step).slice(0, 2).forEach((pos) => {
          root.append(svg("g", { class: "oath-node option inert", transform: `translate(${pos[0]},${pos[1]})` },
            svg("title", {}, "この分岐はどれを選んでもシミュレーションの結果が変わらない（被弾・回復・防御の効果）ので省いています"),
            svg("circle", { r: 26 }), svg("text", { y: 5, class: "oath-glyph" }, "—")));
        });
        continue;
      }
      const choice = branchChoice(branch, pattern);
      const branchLocked = isLocked(branch.unlock_level);
      // 選んでいるものをもう一度押すと選ばない（解放されていれば分岐は選ばずに先へ進める）
      const pick = (i) => setBranch(branch, pattern.leveled && choice === i ? null : i);
      // 円の中の2文字: 選択肢どうしで頭が同じ（限界詠唱・限界攻速…）なら末尾の2文字にする
      const heads = branch.options.map((o) => o.display_name.slice(0, 2));
      const glyph = (name) => (heads.filter((h) => h === name.slice(0, 2)).length > 1 ? name.slice(-2) : name.slice(0, 2));
      branch.options.forEach((opt, i) => {
        const [x, y] = optionsOf(step)[i];
        if (branchLocked) {
          root.append(svg("g", { class: "oath-node option locked", transform: `translate(${x},${y})` },
            svg("title", {}, `${opt.display_name}\n${lockText(branch.unlock_level)}`), svg("circle", { r: 26 }),
            svg("text", { y: 5, class: "oath-glyph" }, lockGlyph(branch.unlock_level)),
            svg("text", { y: 44, class: "oath-caption" }, opt.display_name)));
          return;
        }
        if (step.step === "c") {
          const chosen = choice === i;
          if (chosen) {
            const slot = slotByStep.c;
            root.append(factorNode(slot, x, y, 40, isFocus("c", null), () => focus({ step: "c", option: null }), () => setBranch(branch, i)));
          } else {
            root.append(svg("g", { class: "oath-node option", transform: `translate(${x},${y})`, tabindex: "0", onclick: () => { setBranch(branch, i); } },
              svg("title", {}, `${opt.display_name}の枠に替える`), svg("circle", { r: 26 }),
              svg("text", { y: 5, class: "oath-glyph" }, opt.display_name.slice(0, 2)),
              svg("text", { y: 44, class: "oath-caption" }, opt.display_name)));
          }
          return;
        }
        const g = svg("g", {
          class: `oath-node option ${choice === i ? "on" : ""} ${isFocus(step.step, i) ? "focus" : ""}`,
          transform: `translate(${x},${y})`, tabindex: "0",
          onclick: () => { B.oathFocus = { step: step.step, option: i }; pick(i); },
        }, svg("title", {}, `${opt.display_name}\n${opt.description}`));
        g.append(svg("circle", { r: 30 }));
        g.append(svg("text", { y: 5, class: "oath-glyph" }, glyph(opt.display_name)));
        g.append(svg("text", { y: 48, class: "oath-caption" }, opt.display_name));
        root.append(g);
      });
    }
    box.replaceChildren(head,
      el("div", { class: "oath-layout" }, el("div", { class: "oath-wrap" }, root), el("div", { class: "detail", id: "oath-detail" })),
      el("p", { class: "note" }, "配置はゲーム内の祈願心相晶の画面と同じ（中央が固有効果、左下から反時計回り）。小さいノードを押すと分岐を選び（選んだものをもう一度押すと選ばない）、大きいノード（因子の枠）を押すと右で因子とグレード、その因子の回路に着ける映痕を選べます（円の下の数は 着けた映痕/回路の数）。心相晶のレベルを入れると、解放されていない段は暗くなり使えません（分岐E を選ばないと最終ノードは効きません）。上の「外す」で固有効果・精錬を外せます（精錬を外すと分岐C 以降にも進めません）。"),
      imprintPanel(),
      B.catalog.imprints.length ? el("div", { id: "imprint-values" }, imprintValuesSection()) : "");
    renderOathDetail(pattern, slots, branches);
  }

  function factorNode(slot, x, y, r, focused, onclick) {
    if (slot.locked) {
      const g = svg("g", { class: `oath-node slot locked ${focused ? "focus" : ""}`, transform: `translate(${x},${y})`, tabindex: "0", onclick },
        svg("title", {}, lockText(slot.unlock)));
      g.append(svg("circle", { r, style: `--slot:${TYPE_COLOR[slot.type] || "#888"}` }));
      g.append(svg("text", { y: 5, class: "oath-glyph" }, lockGlyph(slot.unlock)));
      return g;
    }
    const info = slot.index !== undefined ? factorInfo(B.spec.factors[slot.index]) : null;
    // 因子の名前は「X6 G3」の形で出す（長い内部名は円に入らない）
    const m = info && info.name.match(/x(\d+)_g(\d+)$/);
    const label = info ? (m ? `X${m[1]} G${m[2]}` : info.name.slice(0, 10)) : "空き";
    const g = svg("g", { class: `oath-node slot ${info ? "filled" : "empty"} ${focused ? "focus" : ""}`, transform: `translate(${x},${y})`, tabindex: "0", onclick },
      svg("title", {}, info ? `${info.type_label}: ${info.name}\n${info.description}` : "因子が入っていない枠"));
    g.append(svg("circle", { r, style: `--slot:${TYPE_COLOR[slot.type] || "#888"}` }));
    g.append(svg("text", { y: -4, class: "oath-glyph small" }, (B.catalog.factors.find((f) => f.type === slot.type) || {}).type_label || slot.type));
    g.append(svg("text", { y: 14, class: "oath-glyph small" }, label));
    if (slot.imprints) g.append(svg("text", { y: r + 18, class: "oath-caption" }, `映痕 ${slot.imprints}`));
    return g;
  }

  function renderOathDetail(pattern, slots, branches) {
    const detail = $("oath-detail");
    const f = B.oathFocus;
    const parts = [];
    if (!f) {
      parts.push(el("h3", {}, pattern.display_name), el("p", {}, pattern.steps.core.description || ""));
    } else if (f.option !== null && f.option !== undefined) {
      const opt = branches[f.step].options[f.option];
      const chosen = branchChoice(branches[f.step], pattern) === f.option;
      parts.push(el("h3", {}, `分岐${f.step.toUpperCase()}: ${opt.display_name}`), el("p", {}, opt.description),
        chosen ? "" : el("p", { class: "note" }, "選んでいません"));
    } else if (pattern.steps[f.step] && !slots.some((s) => s.step === f.step)) {
      const info = pattern.steps[f.step];
      parts.push(el("h3", {}, info.display_name), el("p", {}, info.description));
      if (isLocked(info.unlock_level)) parts.push(el("p", { class: "note" }, lockText(info.unlock_level)));
    } else {
      const slot = slots.find((s) => s.step === f.step);
      if (slot.locked) parts.push(el("h3", {}, "因子の枠"), el("p", {}, lockText(slot.unlock)));
      else parts.push(...factorEditor(slot));
    }
    detail.replaceChildren(...parts);
  }

  // 因子の名前は「<種類>_x<N>_g<グレード>」。グレードを分けて選ぶ
  function splitFactor(name) {
    const m = name.match(/^(.*)_g(\d+)$/);
    return m ? { base: m[1], grade: Number(m[2]) } : { base: name, grade: null };
  }

  function factorLabel(f) {
    const m = f.name.match(/x(\d+)_g(\d+)$/);
    const summary = (f.description || "").slice(0, 28);
    return `${m ? `X${m[1]}` : f.name} ${summary}`;
  }

  function circuitText(f) {
    const [a, c, e] = f.circuits || [0, 0, 0];
    return [a ? `ステータス${a}` : "", c ? `クラス${c}` : "", e ? `どちらも可${e}` : ""].filter(Boolean).join("・");
  }

  // 因子（グレード違いをまとめたもの）とグレードの2つの選択。onchange(因子の名前 or null)
  function factorPicker(choices, current, onchange, { empty = "（空き）" } = {}) {
    const bases = [];
    const byBase = {};
    for (const f of choices) {
      const { base, grade } = splitFactor(f.name);
      if (!byBase[base]) { byBase[base] = []; bases.push({ base, f }); }
      byBase[base].push({ grade, f });
    }
    const cur = current ? splitFactor(current) : null;
    const grades = cur && byBase[cur.base] ? byBase[cur.base] : [];
    const baseSelect = select(bases.map(({ base, f }) => ({ value: base, label: factorLabel(f) })), cur && cur.base, (v) => {
      if (!v) { onchange(null); return; }
      const list = byBase[v];
      // グレードは今と同じものがあればそのまま、無ければ一番上
      const keep = cur && list.find((x) => x.grade === cur.grade);
      onchange((keep || list[list.length - 1]).f.name);
    }, { empty });
    const gradeSelect = select(grades.map(({ grade, f }) => {
      const circuits = circuitText(f);
      return { value: f.name, label: grade === null ? "—" : `G${grade}${circuits ? `（${circuits}）` : ""}` };
    }), current, (v) => onchange(v));
    if (!grades.length) gradeSelect.disabled = true;
    return el("div", { class: "factor-pick" }, baseSelect, gradeSelect);
  }

  function factorEditor(slot) {
    const current = slot.index !== undefined ? B.spec.factors[slot.index] : null;
    const usedElsewhere = new Set(B.spec.factors.filter((_, i) => i !== slot.index).map((n) => splitFactor(n).base));
    const choices = B.catalog.factors.filter((f) => f.type === slot.type
      && (f.name === current || !usedElsewhere.has(splitFactor(f.name).base)));
    const typeLabel = (choices[0] || {}).type_label || slot.type;
    const info = current && factorInfo(current);
    const out = [el("h3", {}, `${typeLabel}の枠`), factorPicker(choices, current, (v) => setFactor(slot, v))];
    if (info) out.push(el("p", {}, info.description || ""));
    if (info && B.catalog.imprints.length) {
      out.push(el("p", { class: "note" }, `因子回路: ${circuitText(info) || "なし"}`));
      const { factors } = placeImprints();
      const placed = factors.find((f) => f.index === slot.index);
      out.push(...placed.cells.map((cell) => circuitRow(factors, cell)));
    }
    return out;
  }

  // ---- 映痕 ------------------------------------------------------------
  // 効くのは B.spec.imprints（並び）だけで、どの因子に着けたかは効果に関係しない。見せ方は「一覧」と「因子ごと」の2つで、
  // 因子ごとの置き場所は B.spec.imprint_slots（{因子（グレードを除いた名前）: [回路ごとの映痕 or null]}）に持つ。
  // サーバーの BuildSpec には無い画面だけの情報で、無い・合わないところは placeImprints が空いた回路へ割り当てる
  function imprintEffect(name) {
    return B.catalog.imprints.find((e) => e.name === name);
  }

  function parseImprint(text) {
    const [name, value] = text.split(":");
    return { name, value: Number(value) };
  }

  function formatValue(effect, value) {
    if (!effect) return String(value);
    return effect.max_value < 1 ? `${+(value * 100).toFixed(2)}%` : `${value}`;
  }

  // 装備している因子の回路の数（ステータスタイプ・クラスタイプ・ステータス/クラスタイプ）
  function circuitCapacity() {
    const total = [0, 0, 0];
    for (const name of B.spec.factors) {
      const info = factorInfo(name);
      if (info) info.circuits.forEach((n, i) => { total[i] += n; });
    }
    return total;
  }

  const CIRCUIT_LABELS = { attribute: "ステータスタイプ", class: "クラスタイプ", either: "ステータス/クラスタイプ" };

  function imprintCategory(name) {
    const e = imprintEffect(name);
    return e && e.category === "class" ? "class" : "attribute";
  }

  const imprintText = (name, value) => `${name}:${+value.toFixed(6)}`;

  const CIRCUIT_SHORT = { attribute: "ステータス", class: "クラス", either: "どちらも可" };

  // 専用の回路（type が attribute/class）では、種類は行の印で分かるので効果の名前だけにする
  function imprintChoices(type = "either") {
    return B.catalog.imprints.filter((e) => type === "either" || imprintCategory(e.name) === type).map((e) => ({
      value: e.name, label: `${type !== "either" ? "" : `${CIRCUIT_LABELS[e.category] || ""}${e.category === "class" ? "" : `・${e.group}`}: `}${e.display_name}${e.effective ? "" : "（効かない）"}`,
    }));
  }

  function writeImprints(next) {
    B.spec.imprints = next;
    renderPsychoscope();
    changed();
  }

  // 効果の選択。替えたら、値は同じ品質（不朽の値に対する割合）のまま移す。onchange(効果, 値)
  function imprintEffectSelect(imp, type, onchange, options) {
    return select(imprintChoices(type), imp.name, (v) => {
      const effect = imprintEffect(imp.name);
      const ratio = effect ? imp.value / effect.max_value : 1;
      onchange(v, v ? imprintEffect(v).max_value * ratio : 0);
    }, options);
  }

  // 値の入力（率は % で入れる）。onchange(値)
  function imprintValueInput(imp, onchange) {
    const effect = imprintEffect(imp.name);
    const percent = effect && effect.max_value < 1;
    return el("input", {
      type: "number", step: percent ? "0.1" : "1", min: "0",
      value: percent ? +(imp.value * 100).toFixed(3) : imp.value,
      title: effect ? `不朽の値 ${formatValue(effect, effect.max_value)}` : "",
      onchange: (ev) => {
        if (!effect) return;
        let v = Number(ev.target.value);
        if (percent) v /= 100;
        onchange(Math.min(Math.max(v, 0), effect.max_value));
      },
    });
  }

  // 映痕を因子の回路へ割り当てる。cells の index は B.spec.imprints の番号（空きは null）、rest は収まらなかった番号。
  // 覚えている場所 → 同じ因子の空き → 空いている回路 の順。ビルドは書き換えない。
  // factors の並びは祈願心相晶の段の順（第六感1 → 共通防御 → 分岐C → クラス防御 → 第六感2。枠に入らない因子は最後）
  function placeImprints() {
    const imprints = B.spec.imprints;
    const saved = B.spec.imprint_slots || {};
    const left = new Set(imprints.keys());
    const pattern = currentPattern();
    const filled = pattern && pattern.oath ? factorSlots(pattern).filter((s) => s.index !== undefined) : [];
    const stepOf = new Map(filled.map((s) => [s.index, s.step]));
    const order = [...new Set([...stepOf.keys(), ...B.spec.factors.keys()])];
    const factors = order.map((index) => {
      const name = B.spec.factors[index];
      const info = factorInfo(name);
      const [a, c, e] = (info && info.circuits) || [0, 0, 0];
      const types = [...Array(a).fill("attribute"), ...Array(c).fill("class"), ...Array(e).fill("either")];
      return { name, index, step: stepOf.get(index), base: splitFactor(name).base, info, cells: types.map((type) => ({ type, index: null })) };
    });
    const category = (i) => imprintCategory(parseImprint(imprints[i]).name);
    const put = (cell, i) => { cell.index = i; left.delete(i); };
    const take = (text) => [...left].find((i) => imprints[i] === text);
    // 専用の回路を先に使う（cells は専用 → どちらも可 の順なので、因子をまたぐときだけ並べ替える）
    const freeCell = (cells, cat) => cells.find((x) => x.index === null && x.type === cat)
      || cells.find((x) => x.index === null && x.type === "either");
    for (const f of factors) {
      f.cells.forEach((cell, k) => {
        const i = take((saved[f.base] || [])[k]);
        if (i !== undefined && (cell.type === "either" || cell.type === category(i))) put(cell, i);
      });
    }
    for (const f of factors) {
      (saved[f.base] || []).forEach((text, k) => {
        if (!text || (f.cells[k] && f.cells[k].index !== null && imprints[f.cells[k].index] === text)) return;
        const i = take(text);
        const cell = i !== undefined && freeCell(f.cells, category(i));
        if (cell) put(cell, i);
      });
    }
    const all = factors.flatMap((f) => f.cells);
    for (const i of [...left]) {
      const cat = category(i);
      let cell = freeCell(all, cat);
      if (!cell) {
        // 「どちらも可」を占めている別の種類の映痕を、空いている専用の回路へ動かせば収まることがある
        const other = cat === "class" ? "attribute" : "class";
        const room = all.find((x) => x.index === null && x.type === other);
        cell = room && all.find((x) => x.type === "either" && category(x.index) === other);
        if (cell) room.index = cell.index;
      }
      if (cell) put(cell, i);
    }
    return { factors, rest: [...left] };
  }

  // 映痕を別のものに替えたとき、覚えている場所も一緒に替える（場所が動かないように）
  function renameInSlots(from, to, limit = Infinity) {
    if (!B.spec.imprint_slots) return;
    let n = 0;
    B.spec.imprint_slots = Object.fromEntries(Object.entries(B.spec.imprint_slots).map(([base, texts]) =>
      [base, texts.map((t) => (from.includes(t) && n++ < limit ? to : t))]));
  }

  function imprintPanel() {
    if (!B.catalog.imprints.length) return "";
    const [a, c, either] = circuitCapacity();
    const imprints = B.spec.imprints.map(parseImprint);
    const used = { attribute: 0, class: 0 };
    for (const imp of imprints) used[imprintCategory(imp.name)] += 1;
    const overflow = Math.max(0, used.attribute - a) + Math.max(0, used.class - c);
    const leftover = Math.max(0, overflow - either);
    const free = a + c + either - imprints.length;
    const viewButton = (view, label) => el("button", {
      type: "button", class: B.imprintView === view ? "on" : "", "aria-pressed": String(B.imprintView === view),
      onclick: () => {
        B.imprintView = view;
        try { localStorage.setItem(IMPRINT_VIEW_KEY, view); } catch (e) { /* 保存できなくても動く */ }
        renderPsychoscope();
      },
    }, label);
    return el("div", { class: "imprint-panel" },
      el("div", { class: "imprint-head" }, el("h3", {}, `映痕（${imprints.length}個）`),
        el("div", { class: "imprint-view", role: "group", "aria-label": "映痕の表示" },
          viewButton("list", "一覧"), viewButton("factor", "因子ごと"))),
      el("div", { class: "imprint-capacity note" },
        el("span", {}, `ステータスタイプの回路 ${Math.min(used.attribute, a)} / ${a}`),
        el("span", {}, `クラスタイプの回路 ${Math.min(used.class, c)} / ${c}`),
        el("span", {}, `ステータス/クラスタイプの回路 ${Math.min(overflow, either)} / ${either}`),
        el("span", {}, `空き ${Math.max(0, free)}`)),
      ...(B.imprintView === "factor" ? imprintsByFactor() : imprintList(imprints, free)),
      leftover ? el("p", { class: "error" }, `回路に収まらない映痕が${leftover}個あります（因子の回路が足りません）`) : "",
      el("p", { class: "note" }, B.imprintView === "factor"
        ? "並びは祈願心相晶の段の順です。因子の回路ごとに映痕を選びます（上の図で因子の枠を押すと、右でも選べます。空きに選ぶと不朽の値で入り、「（空き）」で外す）。左の印をドラッグすると、別の因子の回路へ移すか、そこの映痕と入れ替えます。どの因子の回路に着けても効果は同じで、着けた場所はビルドと一緒に保存します。場所が決まっていない映痕（一覧で足したもの・最適化の結果など）は、空いている回路へ順に割り当てて見せます。"
        : "同じ効果・同じ値の映痕は1行にまとめ、右の数で個数を変えます（0 で外す）。回路の数は装備している因子とそのグレードで決まり、どの因子の回路に着けても効果は同じです。"));
  }

  // 一覧: 同じ映痕（効果と値が同じ）は1行にまとめて個数で持つ
  function imprintList(imprints, free) {
    const groups = [];
    imprints.forEach((imp, index) => {
      const g = groups.find((x) => x.name === imp.name && x.value === imp.value);
      if (g) g.indices.push(index); else groups.push({ name: imp.name, value: imp.value, indices: [index] });
    });
    // そのグループの映痕をすべて name:value に置き換え、個数を count にする
    const rewrite = (group, name, value, count) => {
      const text = imprintText(name, value);
      renameInSlots(group.indices.map((i) => B.spec.imprints[i]), text);
      const next = B.spec.imprints.filter((_, i) => !group.indices.includes(i));
      const at = Math.min(group.indices[0], next.length);
      next.splice(at, 0, ...Array.from({ length: count }, () => text));
      writeImprints(next);
    };
    const rows = groups.map((group) => {
      const effect = imprintEffect(group.name);
      const category = imprintCategory(group.name);
      const count = group.indices.length;
      const countInput = el("input", {
        type: "number", min: "0", step: "1", value: count, title: "個数（0 で外す）",
        onchange: (ev) => {
          const n = Math.max(0, Math.floor(Number(ev.target.value) || 0));
          rewrite(group, group.name, group.value, Math.min(n, count + Math.max(0, free)));
        },
      });
      return el("div", { class: "imprint-row" }, el("span", { class: `circuit-type ${category}` }, CIRCUIT_LABELS[category]),
        imprintEffectSelect(group, "either", (name, value) => { if (name) rewrite(group, name, value, count); }),
        imprintValueInput(group, (value) => rewrite(group, group.name, value, count)),
        el("span", { class: "note" }, effect ? `/ ${formatValue(effect, effect.max_value)}` : ""),
        el("span", { class: "imprint-count" }, "×", countInput));
    });
    const add = select(imprintChoices(), null, (v) => {
      if (v) writeImprints([...B.spec.imprints, imprintText(v, imprintEffect(v).max_value)]);
    }, { empty: free > 0 ? "映痕を足す（不朽の値で入ります）…" : "回路の空きがありません" });
    if (free <= 0) add.disabled = true;
    return [el("div", { class: "imprint-rows" }, ...rows), add];
  }

  // 映痕を別の回路へドラッグで移す（着いていれば入れ替える）。from・to は placeImprints の [因子の番目, 回路の番目]。
  // 回路の種類に合わない組は動かせない
  function canSwapImprints(factors, from, to) {
    const a = factors[from[0]].cells[from[1]], b = factors[to[0]].cells[to[1]];
    const fits = (cell, i) => i === null || cell.type === "either"
      || cell.type === imprintCategory(parseImprint(B.spec.imprints[i]).name);
    return a !== b && fits(b, a.index) && fits(a, b.index);
  }

  function swapImprints(factors, from, to) {
    const a = factors[from[0]].cells[from[1]], b = factors[to[0]].cells[to[1]];
    [a.index, b.index] = [b.index, a.index];
    B.spec.imprint_slots = Object.fromEntries(factors.map((f) =>
      [f.base, f.cells.map((x) => (x.index === null ? null : B.spec.imprints[x.index]))]));
    writeImprints(B.spec.imprints);
  }

  function setupImprintDrag(row, handle, factors, from) {
    const rowsOf = () => [...document.querySelectorAll("#b-tab-psychoscope .imprint-row[data-cell]")];
    const cellOf = (r) => r.dataset.cell.split(":").map(Number);
    window.ResoSim.makeDraggable(handle, {
      onStart: () => {
        for (const r of rowsOf()) r.classList.add(canSwapImprints(factors, from, cellOf(r)) ? "drop-ok" : "drop-no");
        row.classList.add("drag-source");
      },
      onEnd: () => rowsOf().forEach((r) => r.classList.remove("drop-ok", "drop-no", "drag-source")),
      find: (x, y) => {
        const under = document.elementFromPoint(x, y);
        const r = under && under.closest(".imprint-row[data-cell]");
        return r && canSwapImprints(factors, from, cellOf(r)) ? r : null;
      },
      show: (target) => rowsOf().forEach((r) => r.classList.toggle("drop-over", r === target)),
      onDrop: (target) => swapImprints(factors, from, cellOf(target)),
    });
  }

  // 因子の回路1つの行（「因子ごと」と、祈願心相晶で因子を選んだときの右の欄で使う）。factors は placeImprints のもの
  function circuitRow(factors, cell) {
    // cell の映痕を text（null なら外す）にし、今見えている置き場所をそのまま覚える
    const setCell = (text) => {
      const next = [...B.spec.imprints];
      const texts = new Map(factors.flatMap((f) => f.cells).map((x) => [x, x.index === null ? null : next[x.index]]));
      texts.set(cell, text);
      if (cell.index === null) { if (text) next.push(text); }
      else if (text) next[cell.index] = text;
      else next.splice(cell.index, 1);
      B.spec.imprint_slots = Object.fromEntries(factors.map((f) => [f.base, f.cells.map((x) => texts.get(x))]));
      writeImprints(next);
    };
    const at = factors.findIndex((f) => f.cells.includes(cell));
    const where = [at, factors[at].cells.indexOf(cell)];
    const filled = cell.index !== null;
    const tag = el("span", { class: `circuit-type ${cell.type}`, title: `${CIRCUIT_LABELS[cell.type]}の回路${filled ? "（ドラッグでほかの回路の映痕と入れ替え）" : ""}` },
      filled ? el("span", { class: "grip" }, "⠿") : "", CIRCUIT_SHORT[cell.type]);
    if (!filled) {
      return el("div", { class: "imprint-row by-factor", "data-cell": where.join(":") }, tag, select(imprintChoices(cell.type), null,
        (v) => { if (v) setCell(imprintText(v, imprintEffect(v).max_value)); }, { empty: "（空き）" }));
    }
    const imp = parseImprint(B.spec.imprints[cell.index]);
    const effect = imprintEffect(imp.name);
    const row = el("div", { class: "imprint-row by-factor", "data-cell": where.join(":") }, tag,
      imprintEffectSelect(imp, cell.type, (name, value) => setCell(name ? imprintText(name, value) : null), { empty: "（空き）" }),
      imprintValueInput(imp, (value) => setCell(imprintText(imp.name, value))),
      el("span", { class: "note" }, effect ? `/ ${formatValue(effect, effect.max_value)}` : ""));
    setupImprintDrag(row, tag, factors, where);
    return row;
  }

  // 因子ごと: 因子の回路1つにつき1行
  function imprintsByFactor() {
    const { factors, rest } = placeImprints();
    const focused = (f) => f.step && B.oathFocus && B.oathFocus.step === f.step && B.oathFocus.option === null;
    const cards = factors.map((f) => el("div", { class: `imprint-factor ${focused(f) ? "focus" : ""}` },
      el("div", { class: "imprint-factor-name", title: (f.info && f.info.description) || "" },
        `${f.info ? `${f.info.type_label} ${factorLabel(f.info)}` : f.name}`,
        el("span", { class: "note" }, ` G${splitFactor(f.name).grade ?? "—"}・${f.cells.filter((x) => x.index !== null).length}/${f.cells.length}`)),
      ...f.cells.map((cell) => circuitRow(factors, cell))));
    const out = [factors.length ? el("div", { class: "imprint-factors" }, ...cards)
      : el("p", { class: "note" }, "因子を装備すると、その回路に映痕を着けられます。")];
    if (rest.length) {
      out.push(el("div", { class: "imprint-factor" }, el("div", { class: "imprint-factor-name" }, "回路に収まらない映痕"),
        ...rest.map((i) => {
          const imp = parseImprint(B.spec.imprints[i]);
          const effect = imprintEffect(imp.name);
          return el("div", { class: "imprint-rest" },
            el("span", {}, `${effect ? effect.display_name : imp.name} ${formatValue(effect, imp.value)}`),
            el("button", { type: "button", onclick: () => writeImprints(B.spec.imprints.filter((_, k) => k !== i)) }, "外す"));
        })));
    }
    return out;
  }

  // S3 の潜在心相晶など、骨格の配置を持たないパターン
  function renderGenericPattern(pattern) {
    const box = el("div", {});
    for (const branch of pattern.branches) {
      const choice = B.spec.factor_selections[branch.index] ?? 0;
      box.append(el("label", { class: "row" }, el("span", {}, branch.display_name),
        select(branch.options.map((o, i) => ({ value: i, label: `${o.display_name}${o.description ? ` — ${o.description.slice(0, 40)}` : ""}` })),
          choice, (v) => setBranch(branch, Number(v)))));
    }
    box.append(el("h3", {}, "因子"));
    B.spec.factors.forEach((name, i) => {
      const info = factorInfo(name);
      const others = new Set(B.spec.factors.filter((_, j) => j !== i).map((n) => splitFactor(n).base));
      const choices = B.catalog.factors.filter((f) => (!info || f.type === info.type)
        && (f.name === name || !others.has(splitFactor(f.name).base)));
      box.append(el("div", { class: "row" }, el("span", {}, info ? info.type_label : "?"),
        factorPicker(choices, name, (v) => {
          const fs = [...B.spec.factors];
          if (v) fs[i] = v; else fs.splice(i, 1);
          B.spec.factors = fs; renderPsychoscope(); changed();
        }, { empty: "（外す）" })));
    });
    const add = select(B.catalog.factors.map((f) => ({ value: f.name, label: `${f.type_label}: ${f.name}` })), null,
      (v) => { if (v) { B.spec.factors = [...B.spec.factors, v]; renderPsychoscope(); changed(); } }, { empty: "因子を足す…" });
    box.append(add, el("p", { class: "note" }, "このシーズンの心相儀はゲーム画面の配置をまだ写していないので一覧で選びます。"));
    return box;
  }

  // ---- 料理・薬・味方 --------------------------------------------------------
  function renderMisc() {
    const cat = B.catalog;
    const byCategory = {};
    for (const c of cat.consumables) (byCategory[c.category] = byCategory[c.category] || []).push(c);
    const box = el("div", {}, baseStatSection(), el("h3", {}, "料理・薬"));
    for (const [category, items] of Object.entries(byCategory)) {
      const current = B.spec.consumables.find((n) => items.some((c) => c.name === n));
      const chosen = items.find((c) => c.name === current);
      box.append(el("label", { class: "row" }, el("span", {}, items[0].category_label),
        select(items.map((c) => ({ value: c.name, label: `${c.display_name} — ${c.description}` })), current, (v) => {
          B.spec.consumables = [...B.spec.consumables.filter((n) => !items.some((c) => c.name === n)), ...(v ? [v] : [])];
          renderMisc();
          changed();
        }, { empty: "なし" })));
      if (chosen) box.append(el("p", { class: "note effect" }, `効果: ${chosen.description}`));
    }
    box.append(el("h3", {}, "味方のバフ"),
      el("p", { class: "note" }, "最適化では条件として付いて回ります（最適化はこれを動かしません）。"));
    for (const ally of cat.allies) {
      const index = B.spec.allies.findIndex((a) => a.split(":")[0] === ally.name);
      const on = index >= 0;
      const params = on ? Object.fromEntries(B.spec.allies[index].split(":").slice(1).map((p) => p.split("="))) : {};
      const write = (enabled, values) => {
        const allies = B.spec.allies.filter((a) => a.split(":")[0] !== ally.name);
        if (enabled) {
          const extra = Object.entries(values).filter(([k, v]) => v !== "" && Number(v) !== ally.params[k]).map(([k, v]) => `${k}=${v}`);
          allies.push([ally.name, ...extra].join(":"));
        }
        B.spec.allies = allies;
        renderMisc();
        changed();
      };
      const checkbox = el("input", { type: "checkbox", onchange: (e) => write(e.target.checked, params) });
      checkbox.checked = on;
      const row = el("div", { class: "ally" }, el("label", { class: "check" }, checkbox, ally.display_name, el("code", {}, ally.name)));
      if (on) {
        for (const [k, d] of Object.entries(ally.params)) {
          row.append(el("label", { class: "inline param" }, el("span", {}, k),
            el("input", { type: "number", value: params[k] ?? d, onchange: (e) => write(true, { ...params, [k]: e.target.value }) })));
        }
      }
      box.append(row);
    }
    $("b-tab-misc").replaceChildren(box);
    updateBaseStatus();
  }

  // ---- 全体 --------------------------------------------------------------

  // ---- モジュール ----------------------------------------------------------
  const MOD = { inventory: null, upload: null, filter: "", slot: 0, values: null, valuesJob: null, polling: null, error: null };
  const pct = (v, digits = 2) => (v === null || v === undefined ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`);

  function coreInfo(name) {
    return B.catalog.modules.cores.find((c) => c.name === name) || { name, display_name: name, levels: [] };
  }

  function qualityOf(cores) {
    return B.catalog.modules.qualities.find((q) => q.caps.length === cores.length) || B.catalog.modules.qualities[0];
  }

  function itemText(cores) {
    return cores.map(([name, level]) => `${coreInfo(name).display_name}${level}`).join("・");
  }

  function setModuleItems(items) {
    B.spec.module_items = items;
    renderModules();
    changed();
  }

  function moduleCard(cores, index) {
    const mc = B.catalog.modules;
    const quality = qualityOf(cores);
    const update = (next) => {
      const items = B.spec.module_items.map((c) => c.map((x) => [...x]));
      items[index] = next;
      setModuleItems(items);
    };
    const card = el("div", { class: `module-card q-${quality.name}${MOD.slot === index ? " selected" : ""}`,
      onclick: () => { MOD.slot = index; renderModules(); } });
    card.append(el("div", { class: "module-head" },
      el("b", {}, `モジュール${index + 1}`),
      select(mc.qualities.map((q) => ({ value: q.name, label: `${q.label}・${q.caps.length}枠` })), quality.name, (v) => {
        const q = mc.qualities.find((x) => x.name === v);
        const next = cores.slice(0, q.caps.length).map(([n, l], i) => [n, Math.min(l, q.caps[i])]);
        const used = new Set(next.map(([n]) => n));
        while (next.length < q.caps.length) {
          const free = mc.cores.find((c) => !c.kiwami && !used.has(c.name));
          used.add(free.name);
          next.push([free.name, 1]);
        }
        // 極は金の1枠目だけ
        if (q.name !== "gold" && next.some(([n]) => coreInfo(n).kiwami)) {
          for (const pair of next) if (coreInfo(pair[0]).kiwami) {
            const free = mc.cores.find((c) => !c.kiwami && !next.some(([n]) => n === c.name));
            pair[0] = free.name;
          }
        }
        update(next);
      }),
      el("button", { title: "外す", onclick: (e) => {
        e.stopPropagation();
        const items = B.spec.module_items.filter((_, i) => i !== index);
        MOD.slot = Math.min(MOD.slot, Math.max(0, items.length - 1));
        setModuleItems(items);
      } }, "外す")));
    cores.forEach(([name, level], slot) => {
      const cap = quality.caps[slot];
      const choices = mc.cores.filter((c) => (c.kiwami ? quality.name === "gold" && slot === 0 : true)
        && (c.name === name || !cores.some(([n]) => n === c.name)));
      const levelInput = el("input", { type: "number", min: 1, max: cap, value: level, class: "module-level",
        onchange: (e) => {
          const next = cores.map((x) => [...x]);
          next[slot][1] = Math.max(1, Math.min(cap, Number(e.target.value) || 1));
          update(next);
        } });
      card.append(el("div", { class: "module-slot" },
        el("span", { class: "note" }, `${slot + 1}枠`),
        select(choices.map((c) => ({ value: c.name, label: c.display_name })), name, (v) => {
          const next = cores.map((x) => [...x]);
          next[slot][0] = v;
          update(next);
        }),
        levelInput,
        el("span", { class: "note" }, `/${cap}`)));
    });
    card.querySelectorAll("select, input, button").forEach((c) => c.addEventListener("click", (e) => e.stopPropagation()));
    return card;
  }

  function moduleTotalsTable() {
    const ev = B.evaluation && B.evaluation.modules;
    if (!ev) return el("p", { class: "note" }, "計算しています…");
    const thresholds = B.catalog.modules.thresholds;
    const rows = ev.totals.map((row) => {
      const next = thresholds.find((t) => t > row.total);
      const info = coreInfo(row.name);
      return el("tr", {},
        el("th", {}, row.display_name),
        el("td", { class: "num" }, row.total),
        el("td", { class: "num" }, row.level ? `Lv${row.level}` : "—"),
        el("td", { class: "num note" }, next ? `あと${next - row.total}` : "最大"),
        el("td", { class: "note" }, row.level ? info.levels[row.level - 1] || "" : ""));
    });
    return el("div", {},
      el("table", { class: "stats module-totals" },
        el("thead", {}, el("tr", {}, el("th", {}, "効果"), el("th", { class: "num" }, "合計"), el("th", { class: "num" }, "段"),
          el("th", { class: "num" }, "次の段"), el("th", {}, "今の段の効果（数値の分）"))),
        el("tbody", {}, ...rows)),
      el("p", { class: "note" }, `リンク効果 ${ev.links}（1つにつき筋力・知力・敏捷・耐久力 +2）。段は合計 ${thresholds.join("/")} で Lv1〜6。`));
  }

  async function loadInventory() {
    try { MOD.inventory = await api("/api/modules/inventory"); } catch (e) { MOD.inventory = { count: 0, items: [], error: e.message }; }
  }

  function inventorySection() {
    const inv = MOD.inventory;
    const box = el("div", {}, el("h3", {}, "手持ち（モジュールの JSON）"));
    // 読み込むと欄ごと描き直す（ファイルの選択は消える）ので、結果はファイル名と一緒にこの欄へ出す
    const file = el("input", { type: "file", accept: ".json,application/json", onchange: async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      MOD.upload = { text: `「${f.name}」を読み込んでいます…`, error: false };
      renderModules();
      try {
        MOD.inventory = await api("/api/modules/inventory", { method: "POST", body: { text: await f.text() } });
        const skipped = MOD.inventory.skipped ? `（読めない ${MOD.inventory.skipped} 個は除きました${
          MOD.inventory.errors && MOD.inventory.errors.length ? `: ${MOD.inventory.errors[0]}` : ""}）` : "";
        MOD.upload = { text: `「${f.name}」から手持ちを ${MOD.inventory.count} 個読み込みました${skipped}`, error: false };
      } catch (error) {
        MOD.upload = { text: `「${f.name}」を読み込めませんでした: ${error.message}`, error: true };
      }
      note(MOD.upload.text, MOD.upload.error);
      renderModules();
    } });
    box.append(el("div", { class: "build-bar" }, el("label", { class: "inline" }, el("span", {}, "読み込む"), file),
      inv && inv.count ? el("button", { class: "danger", onclick: async () => {
        if (!confirm("読み込んだ手持ちを消しますか？")) return;
        await api("/api/modules/inventory", { method: "DELETE" });
        MOD.upload = null;
        await loadInventory();
        renderModules();
      } }, "手持ちを消す") : ""));
    if (MOD.upload) box.append(el("p", { class: MOD.upload.error ? "note error" : "note" }, MOD.upload.text));
    if (!inv) { box.append(el("p", { class: "note" }, "読み込んでいます…")); return box; }
    if (!inv.count) { box.append(el("p", { class: "note" }, "まだありません。手持ちのモジュールを書いた JSON（書き方は README の「モジュールの手持ちの JSON」。BPSR-ZDPS の ModulesSaveData.json も読めます）を選ぶと、ここから装備に入れたり、価値表で5個を選んだりできます。")); return box; }
    const cores = [...new Set(inv.items.flatMap((i) => i.cores.map(([n]) => n)))];
    const filter = select(cores.map((n) => ({ value: n, label: coreInfo(n).display_name })), MOD.filter, (v) => { MOD.filter = v || ""; renderModules(); }, { empty: "すべての効果" });
    const matching = inv.items.filter((i) => !MOD.filter || i.cores.some(([n]) => n === MOD.filter))
      .map((i) => ({ ...i, link: i.cores.reduce((a, [, l]) => a + l, 0), focus: MOD.filter ? (i.cores.find(([n]) => n === MOD.filter) || [0, 0])[1] : 0 }))
      .sort((a, b) => b.focus - a.focus || b.link - a.link);
    const target = B.spec.module_items && B.spec.module_items.length < 5 ? "足す" : `モジュール${MOD.slot + 1}と入れ替える`;
    box.append(el("div", { class: "build-bar" }, el("span", {}, `${inv.count} 個`), filter,
      el("span", { class: "note" }, `「${target}」で装備に入れます（入れ替える先は上のカードをクリックして選ぶ）`)));
    const list = el("ul", { class: "inventory-list" }, ...matching.slice(0, 80).map((item) => el("li", { class: `q-${item.quality}` },
      el("span", { class: "chip" }, item.label),
      el("span", {}, itemText(item.cores)),
      el("span", { class: "note" }, `リンク${item.link}`),
      el("button", { onclick: () => {
        const items = (B.spec.module_items || []).map((c) => c.map((x) => [...x]));
        if (items.length < 5) items.push(item.cores.map((x) => [...x]));
        else items[MOD.slot] = item.cores.map((x) => [...x]);
        setModuleItems(items);
      } }, target))));
    box.append(list);
    if (matching.length > 80) box.append(el("p", { class: "note" }, `ほか ${matching.length - 80} 個（効果で絞り込んでください）`));
    return box;
  }

  function jobLabel(j) {
    return `${window.ResoSim.fmtTime(j.created)} ${j.name || j.title}（${window.ResoSim.STATUS_LABELS[j.status] || j.status}）`;
  }

  const jobPending = (job) => Boolean(job) && (job.status === "running" || job.status === "queued");

  function jobStarted(job, what) {
    note(job.status === "queued" ? `${what}を待ち行列に入れました。前のジョブが終わると始まります`
      : `${what}のジョブを始めました（「最適化」タブの履歴でログも見られます）`);
  }

  // 価値表のジョブの状態を見に行く間隔。Web 版はこのタブの中で聞くだけなので短くし、進み具合を見せる
  const POLL_MS = window.ResoSim.WEB ? 1000 : 4000;

  // 待っている・実行中の価値表の表示。`poll` は中止した後に状態を見直す関数
  function pendingNote(job, poll) {
    const text = el("span", {}, pendingText(job));
    text.dataset.job = job.id;
    return el("p", { class: "note" }, text, " ", el("button", { type: "button", onclick: async () => {
      try { await api(`/api/jobs/${job.id}/cancel`, { method: "POST" }); } catch (error) { note(error.message, true); }
      poll();
    } }, "中止"));
  }

  function pendingText(job) {
    if (job.status === "queued") return "待ち行列に入っています。前のジョブが終わると始まります…";
    const progress = job.progress ? `・シミュレーション ${job.progress.toLocaleString()} 本` : "";
    return `実行中です（${window.ResoSim.fmtTime(job.started || job.created)} 開始${progress}）…`;
  }

  function updatePending(job) {
    document.querySelectorAll("span[data-job]").forEach((n) => { if (n.dataset.job === job.id) n.textContent = pendingText(job); });
  }

  // 表が無いまま終わったジョブの説明（失敗ならログの最後の行）
  async function endedText(job) {
    if (job.status === "cancelled") return "中止しました";
    let last = "";
    try { last = (await api(`/api/jobs/${job.id}/log?offset=0`)).text.trim().split("\n").pop(); } catch (e) { /* ログなし */ }
    return `価値表を作れませんでした${last ? `: ${last}` : ""}`;
  }

  // Web 版には履歴の画面が無いので、結果はここで消す
  function deleteResult(job, done) {
    if (!window.ResoSim.WEB || !job || jobPending(job)) return "";
    return el("button", { type: "button", onclick: async () => {
      if (!confirm(`${jobLabel(job)} の結果を消しますか？`)) return;
      try { await api(`/api/jobs/${job.id}`, { method: "DELETE" }); } catch (error) { note(error.message, true); }
      await window.ResoSim.refreshJobs();
      done();
    } }, "結果を消す");
  }

  function moduleJobs() {
    return (window.ResoSim.state.jobs || []).filter((j) => j.kind === "module_values");
  }

  async function startModuleValues(form) {
    try {
      const job = await api("/api/modules/values", { method: "POST", body: {
        spec: B.spec, preset: B.preset, label: $("b-name").value.trim() || B.preset || "",
        runs: Number(form.runs.value), conditions: [...form.querySelectorAll("input[name=cond]:checked")].map((c) => c.value),
        dummy_hp_wave: form.dummywave.value, dummy_adaptability: form.dummyadapt.value,
        adaptability: form.adapt.value, inventory: form.inventory.checked,
      } });
      MOD.valuesJob = job.id;
      MOD.values = null;
      jobStarted(job, "モジュールの価値表");
      await window.ResoSim.refreshJobs();
      pollModuleJob();
    } catch (error) { note(error.message, true); }
    renderModules();
  }

  async function pollModuleJob() {
    clearTimeout(MOD.polling);
    if (!MOD.valuesJob) return;
    let job;
    try { job = await api(`/api/jobs/${MOD.valuesJob}`); } catch (e) { return; }
    if (jobPending(job)) {
      // 状態が変わったときだけ描き直す（毎回描き直すと開いたドロップダウンが閉じる）
      const changed = !(MOD.status && MOD.status.id === job.id && MOD.status.status === job.status);
      MOD.status = job;
      if (changed && B.tab === "modules") renderModules();
      updatePending(job);
      MOD.polling = setTimeout(pollModuleJob, POLL_MS);
      return;
    }
    MOD.status = job;
    await window.ResoSim.refreshJobs();
    if (job.has_values) await showModuleValues(job.id);
    else { MOD.error = await endedText(job); renderModules(); }
  }

  async function showModuleValues(id) {
    MOD.valuesJob = id;
    MOD.values = null;
    // まだ終わっていないものを選んだら、終わるのを待って表にする
    if (jobPending((window.ResoSim.state.jobs || []).find((j) => j.id === id))) return pollModuleJob();
    try { MOD.values = await api(`/api/jobs/${id}/values`); MOD.error = null; } catch (e) { MOD.values = null; MOD.error = e.message; }
    try { MOD.status = await api(`/api/jobs/${id}`); } catch (e) { /* 消えた */ }
    renderModules();
  }

  function valuesForm() {
    const conditions = (B.catalog.module_conditions || []);
    const hasInventory = MOD.inventory && MOD.inventory.count > 0;
    const f = MOD.form || (MOD.form = { conds: conditions.map((c) => c.name), runs: 64, dummywave: "", dummyadapt: "", adapt: "", inventory: true });
    const form = el("form", { class: "module-form", onsubmit: (e) => { e.preventDefault(); startModuleValues(form); },
      onchange: () => {
        f.conds = [...form.querySelectorAll("input[name=cond]:checked")].map((c) => c.value);
        f.runs = Number(form.runs.value);
        f.dummywave = form.dummywave.value;
        f.dummyadapt = form.dummyadapt.value;
        f.adapt = form.adapt.value;
        f.inventory = form.inventory.checked;
      } },
      el("div", { class: "build-bar" },
        el("span", {}, "状況"),
        ...conditions.map((c) => el("label", { class: "check" }, el("input", { type: "checkbox", name: "cond", value: c.name, checked: f.conds.includes(c.name) }), c.label)),
        el("label", { class: "inline" }, el("span", {}, "本数"),
          el("select", { name: "runs" }, ...[16, 32, 64, 128].map((n) => option(n, `${n}本`, n === f.runs)))),
        el("label", { class: "inline" }, el("span", {}, "極・HP変動を補う割合（かかし）"),
          el("input", { name: "dummywave", type: "number", min: 0, max: 1, step: 0.1, placeholder: "0", class: "short", value: f.dummywave })),
        el("label", { class: "inline" }, el("span", {}, "極・適応力の稼働率（かかし）"),
          el("input", { name: "dummyadapt", type: "number", min: 0, max: 1, step: 0.1, placeholder: "1", class: "short", value: f.dummyadapt })),
        el("label", { class: "inline" }, el("span", {}, "極・適応力の稼働率（実戦）"),
          el("input", { name: "adapt", type: "number", min: 0, max: 1, step: 0.1, placeholder: "0.5", class: "short", value: f.adapt })),
        el("label", { class: "check" }, el("input", { type: "checkbox", name: "inventory", checked: hasInventory && f.inventory, disabled: !hasInventory }), "手持ちから5個を選ぶ"),
        el("button", { type: "submit" }, "価値表を作る")),
      el("p", { class: "note" }, "今の装備・ローテーションのまま、効果ごとに合計を各段にしたときの差を測ります。ほかのジョブの実行中に始めると待ち行列に入ります。"));
    return form;
  }

  function valuesView() {
    const box = el("div", {});
    const jobs = moduleJobs();
    if (jobs.length) {
      box.append(el("div", { class: "build-bar" }, el("span", {}, "結果"),
        select(jobs.map((j) => ({ value: j.id, label: jobLabel(j) })), MOD.valuesJob,
          (v) => { if (v) showModuleValues(v); else { MOD.valuesJob = null; MOD.values = null; renderModules(); } }, { empty: "選ぶ" }),
        deleteResult(jobs.find((j) => j.id === MOD.valuesJob), () => { MOD.valuesJob = null; MOD.values = null; renderModules(); })));
    }
    if (MOD.status && MOD.status.id === MOD.valuesJob && jobPending(MOD.status)) {
      box.append(pendingNote(MOD.status, pollModuleJob));
    } else if (MOD.valuesJob && MOD.values && MOD.status && MOD.status.id === MOD.valuesJob) {
      box.append(window.ResoSim.oldVersionNote(MOD.status));
    } else if (MOD.valuesJob && !MOD.values) {
      box.append(el("p", { class: "note" }, MOD.error || "この結果には表がありません（失敗したか中止した可能性があります。ログを見てください）"));
    }
    const v = MOD.values;
    if (!v) return box;
    box.append(el("p", { class: "note" }, `${v.description}・${v.runs}本・シミュレーション ${v.simulations.toLocaleString()} 本・${v.minutes.toFixed(1)}分`));
    const labels = Object.fromEntries(v.conditions.map((c) => [c.name, c.label]));
    const equip = (items) => el("button", { onclick: () => {
      setModuleItems(items.map((i) => i.cores.map((x) => [...x])));
      note("選んだ一式を装備しました（シミュレーションで確かめられます）");
    } }, "この一式を装備する");
    const itemsList = (items) => el("ul", { class: "module-items" }, ...items.map((i) => el("li", {}, i.label ? el("span", { class: "chip" }, i.label) : "", itemText(i.cores))));
    if (v.cross && v.cross.length) {
      box.append(el("h3", {}, "状況ごとの最良の一式を、すべての状況で比べる（今の一式との差）"));
      for (const row of v.cross) {
        box.append(el("div", { class: "module-combo" },
          el("div", {}, ...Object.entries(row.gains).map(([n, [g, se]]) => el("span", { class: "chip" }, `${labels[n] || n} ${pct(g)} ±${(se * 100).toFixed(2)}%`)), equip(row.items)),
          itemsList(row.items)));
      }
    }
    for (const cond of v.conditions) {
      box.append(el("h3", {}, `${cond.label}（基準 ${(cond.base_mean / 1e6).toFixed(2)}M・リンク1あたり ${pct(cond.link.value, 3)}）`));
      const head = el("tr", {}, el("th", {}, "効果"), ...B.catalog.modules.thresholds.map((t, i) => el("th", { class: "num" }, `Lv${i + 1}(${t})`)), el("th", { class: "num" }, "今"));
      const current = Object.fromEntries(((B.evaluation && B.evaluation.modules && B.evaluation.modules.totals) || []).map((r) => [r.name, r]));
      const best = Math.max(...cond.cores.flatMap((c) => c.levels.map((l) => l.value)), 1e-9);
      const rows = cond.cores.map((c) => el("tr", {},
        el("th", {}, c.display_name),
        ...(c.levels.length ? c.levels.map((l, i) => {
          const cell = el("td", { class: "num heat", title: l.se === null ? "" : `±${(l.se * 100).toFixed(2)}%` }, pct(l.value));
          cell.style.setProperty("--heat", Math.max(0, Math.min(1, l.value / best)).toFixed(3));
          if (current[c.name] && current[c.name].level === i + 1) cell.classList.add("current");
          return cell;
        }) : [el("td", { colspan: 6, class: "note" }, "効かない")]),
        el("td", { class: "num note" }, current[c.name] ? `${current[c.name].total}` : "")));
      box.append(el("div", { class: "table-scroll" }, el("table", { class: "stats module-values" }, el("thead", {}, head), el("tbody", {}, ...rows))));
      if (cond.raced) {
        box.append(el("h3", {}, `手持ちから選んだ一式（${cond.label}。シミュレーションで今の一式と比べた差）`));
        for (const row of cond.raced.slice(0, 6)) {
          box.append(el("div", { class: `module-combo${row.current ? " current" : ""}` },
            el("div", {}, el("b", {}, row.current ? "今の一式" : `${pct(row.gain)} ±${(row.se * 100).toFixed(2)}%`),
              el("span", { class: "note" }, ` ${(row.mean / 1e6).toFixed(2)}M　`),
              row.current ? "" : equip(row.items)),
            itemsList(row.items)));
        }
      }
    }
    return box;
  }

  function renderModules() {
    const box = $("b-tab-modules");
    if (!B.catalog || !B.catalog.modules) return;
    const parts = [el("h3", {}, "装備しているモジュール（5個まで）")];
    if (B.spec.module_items) {
      parts.push(el("div", { class: "module-grid" }, ...B.spec.module_items.map(moduleCard),
        B.spec.module_items.length < 5 ? el("button", { class: "module-add", onclick: () => {
          const items = [...B.spec.module_items, [[B.catalog.modules.cores.find((c) => !c.kiwami).name, 1]]];
          MOD.slot = items.length - 1;
          setModuleItems(items);
        } }, "＋ モジュールを足す") : ""));
    } else {
      parts.push(el("p", { class: "note" }, "このビルドは効果ごとの合計だけを持っています（個体が分かりません）。個体で入力すると、手持ちからの入れ替えや価値表での比較ができます。"),
        el("button", { onclick: () => setModuleItems([]) }, "個体で入力する（空から）"));
    }
    parts.push(el("h3", {}, "効果ごとの合計"), el("div", { id: "module-totals" }, moduleTotalsTable()));
    parts.push(inventorySection());
    parts.push(el("h3", {}, "価値表（効果ごとの価値と手持ちからの選定）"), valuesForm(), valuesView());
    box.replaceChildren(...parts);
  }



  // ---- 映痕の価値表（ジョブで回す。`imprint_values.py --json`） --------------------
  const IMP = { job: null, values: null, status: null, polling: null, error: null, runs: 64, found: {} };

  function renderImprintValues() {
    const box = $("imprint-values");
    if (box) box.replaceChildren(imprintValuesSection());
  }

  async function startImprintValues() {
    try {
      const job = await api("/api/imprints/values", { method: "POST", body: {
        spec: B.spec, preset: B.preset, runs: IMP.runs, label: $("b-name").value.trim() || B.preset || "",
      } });
      IMP.job = job.id;
      IMP.values = null;
      jobStarted(job, "映痕の価値表");
      await window.ResoSim.refreshJobs();
      pollImprintJob();
    } catch (error) { note(error.message, true); }
    renderImprintValues();
  }

  async function pollImprintJob() {
    clearTimeout(IMP.polling);
    if (!IMP.job) return;
    let job;
    try { job = await api(`/api/jobs/${IMP.job}`); } catch (e) { return; }
    const changed = !(IMP.status && IMP.status.id === job.id && IMP.status.status === job.status);
    IMP.status = job;
    if (jobPending(job)) {
      if (changed) renderImprintValues();
      updatePending(job);
      IMP.polling = setTimeout(pollImprintJob, POLL_MS);
      return;
    }
    await window.ResoSim.refreshJobs();
    if (job.has_values) await showImprintValues(job.id);
    else { IMP.error = await endedText(job); renderImprintValues(); }
  }

  async function showImprintValues(id) {
    IMP.job = id;
    IMP.values = null;
    if (jobPending((window.ResoSim.state.jobs || []).find((j) => j.id === id))) return pollImprintJob();
    try { IMP.values = await api(`/api/jobs/${id}/values`); IMP.error = null; } catch (e) { IMP.values = null; IMP.error = e.message; }
    try { IMP.status = await api(`/api/jobs/${id}`); } catch (e) { /* 消えた */ }
    renderImprintValues();
  }

  function imprintValueText(maxValue, value) {
    return maxValue < 1 ? `${+(value * 100).toFixed(2)}%` : `${+value.toFixed(1)}`;
  }

  function imprintValuesSection() {
    const box = el("div", { class: "imprint-values" }, el("h3", {}, "映痕の価値表"));
    const jobs = (window.ResoSim.state.jobs || []).filter((j) => j.kind === "imprint_values");
    const pending = IMP.status && IMP.status.id === IMP.job && jobPending(IMP.status);
    box.append(el("div", { class: "build-bar" },
      el("label", { class: "inline" }, el("span", {}, "本数"),
        select([16, 32, 64, 128].map((n) => ({ value: n, label: `${n}本` })), IMP.runs, (v) => { IMP.runs = Number(v); })),
      el("button", { onclick: startImprintValues }, "価値表を作る"),
      jobs.length ? select(jobs.map((j) => ({ value: j.id, label: jobLabel(j) })), IMP.job,
        (v) => { if (v) showImprintValues(v); else { IMP.job = null; IMP.values = null; renderImprintValues(); } }, { empty: "結果を選ぶ" }) : "",
      deleteResult(jobs.find((j) => j.id === IMP.job), () => { IMP.job = null; IMP.values = null; renderImprintValues(); })),
      el("p", { class: "note" }, "今のビルドに、効果ごとに不朽の値の映痕を1つ足した差・今の映痕を1つ外した損・入れ替えを測ります。ほかのジョブの実行中に始めると待ち行列に入ります。映痕は乱数で手に入るので、出た映痕を評価する物差しとして使います。"));
    if (pending) box.append(pendingNote(IMP.status, pollImprintJob));
    else if (IMP.job && !IMP.values) box.append(el("p", { class: "note" }, IMP.error || "この結果には表がありません（失敗したか中止した可能性があります。ログを見てください）"));
    const v = IMP.values;
    if (!v) return box;
    if (IMP.status && IMP.status.id === IMP.job) box.append(window.ResoSim.oldVersionNote(IMP.status));
    box.append(el("p", { class: "note" }, `${v.description}・${v.runs}本・シミュレーション ${v.simulations.toLocaleString()} 本・${v.minutes.toFixed(1)}分。基準 ${(v.base_mean / 1e6).toFixed(2)}M に対する差`));
    const mine = new Set(B.spec.imprints.map((t) => parseImprint(t).name));
    for (const [category, title] of [["attribute", "ステータスタイプの映痕"], ["class", "クラスタイプの映痕"]]) {
      const all = v.adds.filter((a) => a.category === category);
      const rows = all.filter((a) => a.gain);
      const none = all.filter((a) => !a.gain);
      if (!all.length) continue;
      const best = Math.max(...rows.map((a) => (a.gain ? a.gain.value : 0)), 1e-9);
      box.append(el("h3", {}, `${title}を1つ（不朽の値で）足す価値`));
      const body = rows.map((a) => {
        const key = a.effect;
        const found = IMP.found[key];
        const estimate = a.gain && found !== undefined && found !== "" ? a.gain.value * Number(found) / (a.max_value < 1 ? a.max_value * 100 : a.max_value) : null;
        const input = el("input", { type: "number", min: 0, step: a.max_value < 1 ? 0.1 : 1, class: "short", value: found ?? "",
          placeholder: a.max_value < 1 ? "%" : "値", onchange: (e) => { IMP.found[key] = e.target.value; renderImprintValues(); } });
        const cell = (value) => {
          const td = el("td", { class: "num heat" }, pct(value));
          td.style.setProperty("--heat", Math.max(0, Math.min(1, value / best)).toFixed(3));
          return td;
        };
        return el("tr", { class: mine.has(key) ? "mine" : "" },
          el("th", {}, a.display_name, el("span", { class: "note" }, ` ${a.group}`), mine.has(key) ? el("span", { class: "chip" }, "着けている") : ""),
          el("td", { class: "num" }, imprintValueText(a.max_value, a.max_value)),
          ...(a.gain ? [cell(a.gain.value), el("td", { class: "num note" }, a.gain.se === null ? "" : `±${(a.gain.se * 100).toFixed(2)}%`),
            el("td", { class: "num" }, pct(a.gain.value * 0.75)), el("td", { class: "num" }, pct(a.gain.value * 0.47)),
            el("td", { class: "num" }, input), el("td", { class: "num" }, estimate === null ? "" : pct(estimate))]
            : [el("td", { colspan: 6, class: "note" }, "効果なし")]));
      });
      box.append(el("div", { class: "table-scroll" }, el("table", { class: "stats module-values imprint-table" },
        el("thead", {}, el("tr", {}, el("th", {}, "効果"), el("th", { class: "num" }, "不朽"), el("th", { class: "num" }, "差"), el("th", { class: "num" }, "±"),
          el("th", { class: "num" }, "エピック(75%)"), el("th", { class: "num" }, "卓越(47%)"), el("th", { class: "num" }, "出た値"), el("th", { class: "num" }, "その値なら"))),
        el("tbody", {}, ...body))));
      if (none.length) box.append(el("p", { class: "note" }, `効果なし: ${none.map((a) => a.display_name).join("・")}`));
    }
    box.append(el("p", { class: "note" }, "エピック・卓越は品質の範囲の中ほどを値に比例させた目安。「出た値」に手持ちの映痕の値を入れると、比例で見積もった差が出ます。効果なし＝被ダメージにだけ効く・ジョブの属性と違う・このビルドで撃たないスキル。"));
    if (v.removes.length) {
      box.append(el("h3", {}, "今の映痕を1つ外す損"));
      box.append(el("table", { class: "stats" }, el("tbody", {}, ...[...v.removes].sort((a, b) => a.loss.value - b.loss.value).map((r) => el("tr", {},
        el("th", {}, r.label), el("td", { class: "num note" }, `×${r.count}`),
        el("td", { class: "num" }, pct(r.loss.value)), el("td", { class: "num note" }, r.loss.se === null ? "" : `±${(r.loss.se * 100).toFixed(2)}%`))))));
    }
    if (v.swaps.length) {
      box.append(el("h3", {}, "入れ替え（外すものごとに見積もりの最良を不朽の値で。測定はシミュレーション）"));
      for (const w of v.swaps) {
        const has = B.spec.imprints.includes(w.remove);
        box.append(el("div", { class: "module-combo" },
          el("div", {}, el("b", {}, `${w.remove_label} → ${w.add_label}`),
            el("span", { class: "note" }, `　見積もり ${pct(w.estimate)}・測定 `),
            el("b", { class: w.measured.value > 0 ? "good" : "" }, pct(w.measured.value)),
            el("span", { class: "note" }, w.measured.se === null ? "" : ` ±${(w.measured.se * 100).toFixed(2)}%　`),
            el("button", { disabled: !has, title: has ? "" : "今のビルドにこの映痕がありません", onclick: () => {
              const imprints = [...B.spec.imprints];
              imprints[imprints.indexOf(w.remove)] = w.add;
              B.spec.imprints = imprints;
              renameInSlots([w.remove], w.add, 1);
              renderPsychoscope();
              changed();
              note(`映痕を入れ替えました（${w.remove_label} → ${w.add_label}）`);
            } }, "この入れ替えを当てる"))));
      }
    }
    return box;
  }

  // ---- タイムライン（1本のシミュレーションの経過） ---------------------------
  const TL = { data: null, seed: 0, scale: 24, show: { procs: true, buffs: true, resources: true }, error: null, loading: false };
  const RESOURCE_COLORS = ["#e4572e", "#f3a712", "#4a90d9", "#29a35a", "#9b5de5", "#888"];

  async function runTimeline() {
    TL.loading = true;
    TL.error = null;
    renderTimeline();
    try {
      TL.data = await api("/api/build/timeline", { method: "POST", body: { spec: B.spec, seed: TL.seed } });
    } catch (error) {
      TL.error = error.message;
    }
    TL.loading = false;
    renderTimeline();
  }

  function timelineChart(d) {
    const LABEL_W = 0, ROW = 18, GAP = 4, RES_H = 46, DMG_H = 64;
    const scale = TL.scale;
    const width = Math.ceil(d.end * scale) + 20;
    const rows = [];   // {label, height, draw(g, y)}
    const x = (t) => t * scale;
    const tip = (text) => svg("title", {}, text);
    const fmt = (t) => `${t.toFixed(2)}秒`;
    const pressed = d.lanes.filter((l) => l.pressed);
    const procs = d.lanes.filter((l) => !l.pressed);
    const section = (label) => rows.push({ label, height: 16, section: true, draw: () => {} });

    section("押した手");
    for (const lane of pressed) {
      rows.push({ label: lane.label, note: `${lane.uses.length}回`, height: ROW, draw: (g, y) => {
        for (const [a, b, kind] of lane.spans) {
          g.append(svg("rect", { x: x(a), y: y + 3, width: Math.max(1.5, x(b) - x(a)), height: ROW - 6, rx: 2,
            class: `tl-span ${kind.includes("cancel") ? "cancel" : ""} k-${kind.replace("-cancel", "")}` },
            tip(`${lane.label}: ${fmt(a)}〜${fmt(b)}（${(b - a).toFixed(2)}秒・${kind.includes("cancel") ? "中止" : kind}）`)));
        }
        for (const t of lane.uses) g.append(svg("line", { x1: x(t), x2: x(t), y1: y + 1, y2: y + ROW - 1, class: "tl-use" }, tip(`${lane.label} ${fmt(t)}`)));
        for (const [t, reason] of lane.blocked) g.append(svg("text", { x: x(t), y: y + ROW - 4, class: "tl-blocked", "text-anchor": "middle" }, "×", tip(`${fmt(t)} ${lane.label} を押せなかった（${reason}）`)));
        for (const [t, reason] of lane.skipped || []) g.append(svg("text", { x: x(t), y: y + ROW - 4, class: "tl-skipped", "text-anchor": "middle" }, "−", tip(`${fmt(t)} ${lane.label} の「押す」を飛ばした（${reason}）`)));
      } });
    }
    if (TL.show.procs && procs.length) {
      section("追加発動など");
      for (const lane of procs) {
        rows.push({ label: lane.label, note: `${lane.uses.length}回`, height: ROW - 4, draw: (g, y) => {
          for (const t of lane.uses) g.append(svg("line", { x1: x(t), x2: x(t), y1: y + 2, y2: y + ROW - 6, class: "tl-proc" }, tip(`${lane.label} ${fmt(t)}`)));
        } });
      }
    }
    if (TL.show.buffs && d.buffs.length) {
      section("バフ（付いている割合）");
      for (const buff of d.buffs) {
        rows.push({ label: buff.label, note: `${(buff.uptime * 100).toFixed(0)}%`, height: ROW - 4, draw: (g, y) => {
          for (const [a, b, n] of buff.spans) {
            g.append(svg("rect", { x: x(a), y: y + 2, width: Math.max(1, x(b) - x(a)), height: ROW - 8, rx: 2, class: "tl-buff",
              "fill-opacity": Math.min(1, 0.45 + 0.15 * n) }, tip(`${buff.label}: ${fmt(a)}〜${fmt(b)}${n > 1 ? `（最大 ${n} 重ね）` : ""}`)));
          }
        } });
      }
    }
    if (TL.show.resources && d.resources.length) {
      section("リソース");
      d.resources.forEach((res, i) => {
        const color = RESOURCE_COLORS[i % RESOURCE_COLORS.length];
        rows.push({ label: res.label, note: `上限 ${Math.round(res.maximum).toLocaleString()}`, height: RES_H, draw: (g, y) => {
          const yv = (v) => y + RES_H - 4 - (res.maximum ? Math.max(0, Math.min(1, v / res.maximum)) : 0) * (RES_H - 8);
          let path = "";
          let last = null;
          for (const [t, v] of res.points) {
            path += last === null ? `M${x(t)},${yv(v)}` : `H${x(t)}V${yv(v)}`;   // 階段（値は次の変化まで続く）
            last = v;
          }
          path += `H${x(d.end)}`;
          g.append(svg("rect", { x: 0, y: y + 4, width: x(d.end), height: RES_H - 8, class: "tl-res-bg" }));
          g.append(svg("path", { d: path, class: "tl-res", stroke: color }));
          // 区切りごとの値（ツールチップ用の透明な帯。多すぎないよう 0.5秒刻みで間引く）
          let prev = -1;
          for (const [t, v] of res.points) {
            if (t - prev < 0.5) continue;
            prev = t;
            g.append(svg("rect", { x: x(t) - 3, y: y + 4, width: 6, height: RES_H - 8, class: "tl-hover" },
              tip(`${res.label} ${fmt(t)}: ${Math.round(v).toLocaleString()}（${res.maximum ? (v / res.maximum * 100).toFixed(1) : "-"}%）`)));
          }
        } });
      });
    }
    section("1秒ごとのダメージ");
    const maxSecond = Math.max(...d.damage.per_second, 1);
    rows.push({ label: "ダメージ", note: `最大 ${(maxSecond / 1e6).toFixed(2)}M/秒`, height: DMG_H, draw: (g, y) => {
      d.damage.per_second.forEach((v, i) => {
        const h = v / maxSecond * (DMG_H - 6);
        g.append(svg("rect", { x: x(i) + 1, y: y + DMG_H - 2 - h, width: Math.max(1, scale - 2), height: h, class: "tl-dmg" },
          tip(`${i}〜${i + 1}秒: ${(v / 1e6).toFixed(2)}M`)));
      });
    } });

    let total = 22;
    for (const r of rows) { r.y = total; total += r.height + (r.section ? 2 : GAP); }
    const chart = svg("svg", { width, height: total, viewBox: `0 0 ${width} ${total}`, class: "tl-svg" });
    // 目盛り
    const step = scale >= 40 ? 1 : scale >= 16 ? 5 : 10;
    for (let t = 0; t <= d.end; t += step) {
      chart.append(svg("line", { x1: x(t), x2: x(t), y1: 16, y2: total, class: t % (step * 2) ? "tl-grid" : "tl-grid major" }));
      chart.append(svg("text", { x: x(t) + 2, y: 12, class: "tl-tick" }, `${t}`));
    }
    for (const r of rows) {
      if (r.section) continue;
      const g = svg("g", {});
      r.draw(g, r.y);
      chart.append(g);
    }
    // 計測の開始（最初のヒット）と終わり
    const marks = [[d.first_hit, "最初のヒット（計測の開始）"]];
    if (d.duration) marks.push([d.first_hit + d.duration, "計測の終わり"]);
    for (const [t, label] of marks) chart.append(svg("line", { x1: x(t), x2: x(t), y1: 0, y2: total, class: "tl-mark" }, tip(`${label} ${fmt(t)}`)));
    const labels = el("div", { class: "tl-labels", style: `height:${total}px` },
      ...rows.map((r) => el("div", { class: r.section ? "tl-label section" : "tl-label", style: `top:${r.y}px;height:${r.height}px` },
        el("span", {}, r.label), r.note ? el("span", { class: "note" }, r.note) : "")));
    return el("div", { class: "tl-wrap" }, labels, el("div", { class: "tl-scroll" }, chart));
  }

  function renderTimeline() {
    const box = $("b-tab-timeline");
    if (!B.catalog) return;
    const seedInput = el("input", { type: "number", min: 0, value: TL.seed, class: "short", onchange: (e) => { TL.seed = Math.max(0, Number(e.target.value) || 0); } });
    const toggle = (key, label) => el("label", { class: "check" },
      el("input", { type: "checkbox", checked: TL.show[key], onchange: (e) => { TL.show[key] = e.target.checked; renderTimeline(); } }), label);
    const bar = el("div", { class: "build-bar" },
      el("label", { class: "inline" }, el("span", {}, "seed"), seedInput),
      el("button", { onclick: runTimeline, disabled: TL.loading }, TL.data ? "回し直す" : "1本回して見る"),
      el("label", { class: "inline" }, el("span", {}, "拡大"),
        select([8, 16, 24, 48, 96].map((n) => ({ value: n, label: `${n}px/秒` })), TL.scale, (v) => { TL.scale = Number(v); renderTimeline(); })),
      toggle("procs", "追加発動"), toggle("buffs", "バフ"), toggle("resources", "リソース"));
    const parts = [bar, el("p", { class: "note" },
      "平均ダメージと同じ設定（seed ごとの1本）で回した経過です。押した手の棒は発動・詠唱・継続の間（赤い枠は中止）、縦線は使用、× は押したのに出なかった手、− は「押す」を待たずに飛ばした手（待っても出ない理由があった）。棒の無い所は待ち。バフの棒は濃いほど重なりが多く、リソースは上限に対する割合。点線は計測の始まり（最初のヒット）と終わり。グラフの上にカーソルを置くと値が出ます。")];
    if (TL.loading) parts.push(el("p", { class: "note" }, "回しています…"));
    if (TL.error) parts.push(el("p", { class: "error" }, TL.error));
    const d = TL.data;
    if (d && !TL.loading) {
      const span = d.duration ? d.duration : d.end - d.first_hit;
      parts.push(el("div", { class: "cards" },
        el("div", { class: "card" }, el("div", { class: "k" }, `合計（seed ${d.seed}）`), el("div", { class: "v" }, `${(d.total / 1e6).toFixed(2)}M`),
          el("div", { class: "note" }, `${d.hits.toLocaleString()} ヒット・会心 ${(d.crits / Math.max(1, d.hits) * 100).toFixed(0)}%`)),
        el("div", { class: "card" }, el("div", { class: "k" }, "操作している時間"), el("div", { class: "v" }, `${(d.busy / d.end * 100).toFixed(0)}%`),
          el("div", { class: "note" }, `待ち ${(d.end - d.busy).toFixed(1)}秒 / ${d.end.toFixed(1)}秒`)),
        el("div", { class: "card" }, el("div", { class: "k" }, "計測"), el("div", { class: "v" }, `${span.toFixed(0)}秒`),
          el("div", { class: "note" }, `最初のヒット ${d.first_hit.toFixed(2)}秒から`))));
      if (d.skipped && d.skipped.length) {
        parts.push(el("details", { class: "tl-skips" },
          el("summary", {}, `「押す」を飛ばした手 ${d.skipped.reduce((n, s) => n + s.count, 0)}回`),
          el("table", { class: "stats" },
            el("thead", {}, el("tr", {}, el("th", {}, "スキル"), el("th", {}, "理由"), el("th", {}, "回数"))),
            el("tbody", {}, ...d.skipped.map((s) => el("tr", {}, el("td", {}, s.label), el("td", {}, s.reason), el("td", { class: "num" }, `${s.count}`)))))));
      }
      parts.push(timelineChart(d));
    }
    box.replaceChildren(...parts);
  }

  function renderAll() {
    const cat = B.catalog;
    if (!B.note) note(`${cat.job}・${cat.season_label}${cat.duration ? `・${cat.duration}秒` : ""}${B.preset ? `（プリセット ${B.preset}）` : ""}`);
    renderEquipment();
    renderSkills();
    renderRotation();
    renderAbilities();
    renderPsychoscope();
    renderModules();
    renderTimeline();
    renderMisc();
    renderBattle();
  }

  // ---- 戦闘の条件（シミュレーション・タイムライン・最適化の出発点に使う） ---------------
  function renderBattle() {
    const box = $("b-battle-box");
    if (!B.catalog || !box) return;
    const cat = B.catalog.battle;
    box.replaceChildren(battleEditor(B.spec.battle || {}, (next) => {
      B.spec.battle = next;
      renderBattle();
      changed();
    }, { options: cat, defaultDuration: B.catalog.duration, templateTargetLabel: cat.template_target_label,
         usesSeasonStrength: cat.uses_season_strength, startLabel: cat.start_label, reachSkills: cat.reach_skills }));
    updateBattleSummary();
  }

  function updateBattleSummary() {
    const ev = B.evaluation;
    $("b-battle-summary").textContent = (ev && ev.battle) || "";
  }

  function showTab(name) {
    B.tab = name;
    document.querySelectorAll("#b-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    document.querySelectorAll(".b-tab").forEach((t) => t.classList.toggle("hidden", t.id !== `b-tab-${name}`));
    if (name === "modules") renderModules();
    if (name === "timeline") renderTimeline();
  }

  async function init() {
    await openInitial();
    if (!window.ResoSim.WEB) return;
    window.addEventListener("hashchange", openShared);
    await openShared();
  }

  async function openInitial() {
    // 選択肢（プリセット一覧）が読めるまで待つ
    while (!window.ResoSim.state.options) await new Promise((r) => setTimeout(r, 50));
    while (window.ResoSim.state.builds === undefined) await new Promise((r) => setTimeout(r, 50));
    fillSources();
    await loadInventory();
    document.querySelectorAll("#b-tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
    $("b-load").addEventListener("click", loadSource);
    $("b-name").addEventListener("input", () => { save(); renderCurrent(); });
    $("b-save").addEventListener("click", () => saveBuild(false));
    $("b-save-new").addEventListener("click", () => saveBuild(true));
    $("b-delete").addEventListener("click", deleteBuild);
    $("b-export").addEventListener("click", exportBuild);
    $("b-import").addEventListener("click", () => $("b-import-file").click());
    $("b-import-file").addEventListener("change", importBuild);
    $("b-share").addEventListener("click", shareBuild);
    $("b-simulate").addEventListener("click", simulate);
    $("b-set-base").addEventListener("click", () => {
      if (!B.spec) return;
      const label = $("b-name").value.trim() || (B.preset ? `${B.preset} を編集` : "編集中のビルド");
      setCompare({ label, spec: JSON.parse(JSON.stringify(B.spec)) });
      note(`今のビルド（${label}）を比較の基準にしました。変えると「比較」タブに違いが出ます`);
    });
    $("b-optimize").addEventListener("click", () => {
      if (!B.evaluation || !B.evaluation.ok) { note("組めないビルドは最適化できません", true); return; }
      window.ResoSim.optimizeFromBuild(conditionKey());
    });
    let restored = null;
    try { if (localStorage.getItem(IMPRINT_VIEW_KEY) === "factor") B.imprintView = "factor"; } catch (e) { /* 既定 */ }
    try { restored = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); } catch (e) { restored = null; }
    if (restored && restored.spec) {
      try {
        await setBuild(restored.spec, {
          preset: restored.preset, condition: restored.condition || null, buildId: restored.buildId, name: restored.name || "",
          origin: restored.origin || null, clean: restored.clean === undefined ? null : restored.clean,
        });
        if (restored.compare) setCompare(restored.compare);
        if (restored.buildId) { fillSources(); $("b-source").value = `build:${restored.buildId}`; }
        note("前回編集していたビルドを開きました");
        if (restored.buildId) {
          // 編集中の変更ではなく、保存したままのビルドで比べる（ほかのタブで消していれば何もしない）
          api(`/api/builds/${restored.buildId}`).then(checkSaved, () => {});
        }
        return;
      } catch (e) { /* 読めなければプリセットから */ }
    }
    const first = window.ResoSim.state.options.presets.find((p) => p.season === "s4");
    $("b-source").value = `preset:${first.name}`;
    await loadSource();
  }

  window.ResoSimBuild = {
    openJob,
    conditionsChanged: () => renderCurrent(),
    current: () => (B.spec && B.evaluation && B.evaluation.ok
      ? { spec: B.spec, preset: B.preset, condition: conditionKey(), label: $("b-name").value.trim() || (B.preset ? `${B.preset} を編集` : "編集中") }
      : null),
  };
  init();
})();
