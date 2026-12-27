const PRESET_QUERIES = [
  {
    label: "D05 · 电商平台连带责任（胜出 B3）",
    q: "电子商务平台经营者知道平台内经营者侵害消费者权益未采取必要措施承担什么责任",
    mode: "compare",
  },
  {
    label: "B05 · 格式条款无效（零误判）",
    q: "民法典中什么情形下格式条款无效",
    mode: "compare",
  },
  {
    label: "A05 · 破产债权申报期限（v1.1 修复）",
    q: "企业破产法中债权人申报债权的期限最短和最长分别是多久",
    mode: "compare",
  },
  {
    label: "D04 · 生态侵权因果举证（完整召回）",
    q: "生态环境侵权案件中被告对行为与损害之间不存在因果关系是否承担举证责任",
    mode: "compare",
  },
  {
    label: "B01 · 用人单位不得解除劳动合同",
    q: "劳动法中哪些情形下用人单位不得解除劳动合同",
    mode: "compare",
  },
  {
    label: "B02 · 居住权住宅出租与但书例外",
    q: "民法典规定设立居住权的住宅能否出租，有什么但书例外",
    mode: "wave",
  },
];

const INTENT_NAMES = {
  default: "通用语义",
  anchor: "精准锚点",
  polarity: "极性/例外敏感",
  multi_req: "多要件复合",
  role: "法律主体角色",
};

let currentMode = "compare";
let benchLoaded = false;
let corpusLoaded = false;

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function highlightLegalText(text, anchors = []) {
  let html = esc(text);
  // Highlight exception words
  html = html.replace(/(但是|另有约定的除外|法律另有规定的除外|除外|除非)/g, '<span class="hl-exc">$1</span>');
  // Highlight prohibition words (excluding quantity boundaries)
  html = html.replace(/(不得(?!少于|超过|低于|高于|晚于|早于)|禁止|严禁|无效|无权|不予支持|不承担)/g, '<span class="hl-neg">$1</span>');
  // Highlight article numbers and durations/percents
  html = html.replace(/(第[一二三四五六七八九十百千万0-9]+条(?:之[一二三四五六七八九十0-9]+)?|百分之[一二三四五六七八九十百0-9]+|[一二三四五六七八九十百0-9]+(?:日|个月|年))/g, '<span class="hl-anc">$1</span>');
  return html;
}

function pct(v) {
  const n = Math.max(0, Math.min(1, Number(v || 0)));
  return Math.round(n * 100);
}

function fmt(v, d = 3) {
  if (v === null || v === undefined) return "—";
  return Number(v).toFixed(d);
}

function renderWaveCard(hit) {
  const bd = hit.breakdown || {};
  const phState = bd.phase_state || "none";
  const phLabel = bd.phase_label || "中性匹配";
  const phNote = bd.phase_note || "";
  const dctCombo = Math.max(Number(bd.s_low || 0), Number(bd.s_high || 0));

  return `
    <div class="hit-card phase-${esc(phState)}">
      <div class="hit-head">
        <div>
          <div class="hit-title-wrap">
            <span class="rank-badge">${hit.rank}</span>
            <span class="hit-law">《${esc(hit.law_title)}》</span>
            <span class="hit-art">${esc(hit.article_no)}</span>
            ${bd.category ? `<span class="cat-badge">${esc(bd.category)}</span>` : ""}
          </div>
          ${hit.hierarchy ? `<div class="hier-text">${esc(hit.hierarchy)}</div>` : ""}
        </div>
        <div class="score-pills">
          <span class="score-pill">综合 ${fmt(hit.score, 4)}</span>
          ${bd.S_l3 !== null && bd.S_l3 !== undefined ? `<span class="score-pill l3">L3 ${fmt(bd.S_l3, 3)}</span>` : `<span class="score-pill l3">L2 ${fmt(bd.S_l2, 3)}</span>`}
        </div>
      </div>

      <div class="phase-row">
        <span class="phase-badge ${esc(phState)}">${esc(phLabel)}</span>
        <span class="phase-note">${esc(phNote)}</span>
      </div>

      <div class="hit-text">${highlightLegalText(hit.text, bd.q_anchors || [])}</div>

      <div class="evidence-grid">
        <div>
          <div class="ev-title">四轨能量分布（L1 共振 = ${fmt(bd.E_l1, 3)}）</div>
          <div class="bar-row">
            <span class="bar-label">BM25 词汇</span>
            <div class="bar-track"><div class="bar-fill bm25" style="width:${pct(bd.s_bm25)}%"></div></div>
            <span class="bar-val">${fmt(bd.s_bm25, 2)}</span>
          </div>
          <div class="bar-row">
            <span class="bar-label">语义主弦</span>
            <div class="bar-track"><div class="bar-fill vec" style="width:${pct(bd.s_vec)}%"></div></div>
            <span class="bar-val">${fmt(bd.s_vec, 2)}</span>
          </div>
          <div class="bar-row">
            <span class="bar-label">DCT 谐波</span>
            <div class="bar-track"><div class="bar-fill dct" style="width:${pct(dctCombo)}%"></div></div>
            <span class="bar-val">${fmt(bd.s_low, 2)}</span>
          </div>
          <div class="bar-row">
            <span class="bar-label">精准锚点</span>
            <div class="bar-track"><div class="bar-fill anc" style="width:${pct(bd.s_anc)}%"></div></div>
            <span class="bar-val">${fmt(bd.s_anc, 2)}</span>
          </div>
        </div>

        <div>
          <div class="ev-title">Box 峰谷包络覆盖仪表</div>
          <div class="box-gauges">
            <div class="gauge-box">
              <div class="gauge-num">${pct(bd.Comp)}%</div>
              <div class="gauge-lbl">完整性 Q→D</div>
            </div>
            <div class="gauge-box">
              <div class="gauge-num">${pct(bd.Pur)}%</div>
              <div class="gauge-lbl">纯度 D→Q</div>
            </div>
            <div class="gauge-box">
              <div class="gauge-num">${pct(bd.ReqCov)}%</div>
              <div class="gauge-lbl">要件覆盖</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderB3Card(hit) {
  const bd = hit.breakdown || {};
  return `
    <div class="hit-card b3-card">
      <div class="hit-head">
        <div>
          <div class="hit-title-wrap">
            <span class="rank-badge b3">${hit.rank}</span>
            <span class="hit-law">《${esc(hit.law_title)}》</span>
            <span class="hit-art">${esc(hit.article_no)}</span>
          </div>
          ${hit.hierarchy ? `<div class="hier-text">${esc(hit.hierarchy)}</div>` : ""}
        </div>
        <div class="score-pills">
          <span class="score-pill l3">Rerank ${fmt(hit.score, 4)}</span>
          <span class="score-pill l3">余弦 ${fmt(bd.s_vec, 3)}</span>
        </div>
      </div>
      <div class="hit-text">${highlightLegalText(hit.text)}</div>
      <div class="phase-note">单点向量粗排 + CrossEncoder 重排（无命题相位护栏与 Box 包络覆盖指标）</div>
    </div>
  `;
}

async function runSearch() {
  const q = document.getElementById("queryInput").value.trim();
  if (!q) return;
  const topK = document.getElementById("topKSelect").value;
  const useL3 = document.getElementById("useL3Check").checked;
  const statusEl = document.getElementById("searchStatus");
  const metaEl = document.getElementById("queryMetaBar");
  const resultsEl = document.getElementById("resultsArea");
  const btn = document.getElementById("searchBtn");

  btn.disabled = true;
  statusEl.textContent = currentMode === "compare"
    ? "正在并行计算 Ours（语义波弦）与 B3（单点余弦+Rerank）对照结果..."
    : "正在执行语义波弦三级检索（L1 共振 → L2 包络与相位 → L3 验证）...";
  statusEl.classList.remove("hidden");

  try {
    const params = new URLSearchParams({ q, mode: currentMode, top_k: topK, use_l3: String(useL3) });
    const resp = await fetch(`/api/search?${params.toString()}`);
    if (!resp.ok) throw new Error(await resp.text());
    const data = await resp.json();

    statusEl.classList.add("hidden");
    const intentPills = (data.intents || []).map(i => `<span class="meta-pill">${esc(INTENT_NAMES[i] || i)}</span>`).join("");
    const ancPills = (data.q_anchors || []).map(a => `<span class="meta-pill anchor">${esc(a)}</span>`).join("");
    metaEl.innerHTML = `
      <div class="meta-tags">
        <strong>意图通道：</strong>${intentPills || '<span class="meta-pill">通用</span>'}
        ${ancPills ? `<strong>提取锚点：</strong>${ancPills}` : ""}
      </div>
      <div class="muted">
        ${data.mode === "compare"
          ? `Ours 耗时 ${data.ours.latency_ms} ms ｜ B3 耗时 ${data.b3.latency_ms} ms`
          : `检索耗时 ${data.latency_ms} ms`}
      </div>
    `;
    metaEl.classList.remove("hidden");

    if (data.mode === "wave") {
      resultsEl.innerHTML = data.hits.map(renderWaveCard).join("");
    } else {
      resultsEl.innerHTML = `
        <div class="compare-grid">
          <div>
            <div class="col-header ours">
              <span>Ours · 语义波弦引擎（v1.1）</span>
              <span class="col-latency">${data.ours.latency_ms} ms</span>
            </div>
            ${data.ours.hits.map(renderWaveCard).join("")}
          </div>
          <div>
            <div class="col-header b3">
              <span>B3 · 单点余弦 + bge-reranker-base</span>
              <span class="col-latency">${data.b3.latency_ms} ms</span>
            </div>
            ${data.b3.hits.map(renderB3Card).join("")}
          </div>
        </div>
      `;
    }
  } catch (err) {
    statusEl.textContent = "检索出错：" + err.message;
  } finally {
    btn.disabled = false;
  }
}

async function loadCorpus() {
  const q = document.getElementById("corpusFilterInput").value.trim();
  const cat = document.getElementById("corpusCatSelect").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (cat) params.set("category", cat);
  const resp = await fetch(`/api/stats?${params.toString()}`);
  const data = await resp.json();
  const m = data.meta || {};

  document.getElementById("corpusKpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">已建库法规数</div><div class="kpi-value">${m.num_files ?? "—"}</div><div class="kpi-sub">覆盖法律 / 行政法规 / 司法解释</div></div>
    <div class="kpi-card"><div class="kpi-label">切分条文块数</div><div class="kpi-value">${(m.num_chunks ?? 0).toLocaleString()}</div><div class="kpi-sub">${(m.num_sentences ?? 0).toLocaleString()} 句轴向量</div></div>
    <div class="kpi-card"><div class="kpi-label">本地索引体积</div><div class="kpi-value">${m.index_size_mb ?? "—"} MB</div><div class="kpi-sub">SQLite FTS5 + NumPy 压缩矩阵</div></div>
    <div class="kpi-card"><div class="kpi-label">全量建库耗时</div><div class="kpi-value">${m.total_build_sec ?? "—"} s</div><div class="kpi-sub">纯 CPU 推理 · 支持 SHA-256 增量</div></div>
  `;

  const catSel = document.getElementById("corpusCatSelect");
  if (catSel.options.length <= 1) {
    (data.categories || []).forEach(c => {
      const opt = document.createElement("option");
      opt.value = c;
      opt.textContent = c;
      catSel.appendChild(opt);
    });
  }

  document.getElementById("corpusTableBody").innerHTML = (data.documents || []).map(d => `
    <tr>
      <td><strong>《${esc(d.law_title)}》</strong></td>
      <td><span class="cat-badge">${esc(d.category)}</span></td>
      <td class="num">${d.chunk_count}</td>
      <td class="muted">${esc(d.doc_path)}</td>
    </tr>
  `).join("");
  corpusLoaded = true;
}

function renderBaselineSvg(bt) {
  const systems = ["B1-BM25", "B2-单点余弦", "B3-余弦+Rerank", "Ours-语义波弦"];
  const shortLabels = ["B1 纯BM25", "B2 单点余弦", "B3 余弦+Rerank", "Ours 语义波弦"];
  const metrics = [
    { key: "Recall@5", label: "Recall@5", color: "#3b82f6" },
    { key: "MRR@10", label: "MRR@10", color: "#0ea5e9" },
    { key: "NDCG@5", label: "NDCG@5", color: "#10b981" },
    { key: "Neg_MisRate", label: "否定误判率↓", color: "#ef4444" },
  ];
  const W = 580, H = 290, padL = 42, padR = 16, padT = 20, padB = 64;
  const chartW = W - padL - padR, chartH = H - padT - padB;
  const groupW = chartW / systems.length;
  const barW = 24;

  let grid = "";
  for (let i = 0; i <= 5; i++) {
    const val = i * 0.2;
    const y = padT + chartH * (1 - val);
    grid += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e2e8f0" stroke-dasharray="3,3"/>`;
    grid += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end" font-size="10" fill="#64748b">${val.toFixed(1)}</text>`;
  }

  let bars = "";
  systems.forEach((sys, si) => {
    const gx = padL + si * groupW + (groupW - barW * 4 - 9) / 2;
    metrics.forEach((m, mi) => {
      const v = Number((bt[sys] || {})[m.key] || 0);
      const bh = v * chartH;
      const x = gx + mi * (barW + 3);
      const y = padT + chartH - bh;
      bars += `<rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="3" fill="${m.color}"/>`;
      bars += `<text x="${x + barW / 2}" y="${y - 4}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#334155">${v.toFixed(2)}</text>`;
    });
    bars += `<text x="${padL + si * groupW + groupW / 2}" y="${padT + chartH + 18}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#1e293b">${shortLabels[si]}</text>`;
  });

  let legend = "";
  metrics.forEach((m, i) => {
    const lx = padL + i * 126;
    legend += `<rect x="${lx}" y="${H - 22}" width="11" height="11" rx="2" fill="${m.color}"/>`;
    legend += `<text x="${lx + 16}" y="${H - 13}" font-size="11" fill="#475569">${m.label}</text>`;
  });

  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="auto">${grid}${bars}${legend}</svg>`;
}

function renderAblationSvg(full, at) {
  const keys = ["w/o BM25", "w/o DCT谐波", "w/o 锚点轨", "w/o Box峰谷包络", "w/o L3验证器", "w/o 命题相位"];
  const labels = ["去 BM25", "去 DCT谐波", "去 锚点轨", "去 Box包络", "去 L3验证器", "去 命题相位"];
  const W = 580, H = 290, padL = 92, padR = 46, padT = 18, padB = 46;
  const chartW = W - padL - padR, chartH = H - padT - padB;
  const zeroX = padL + chartW / 2;
  const maxAbs = 0.10;
  const rowH = chartH / keys.length;

  let lines = `<line x1="${zeroX}" y1="${padT}" x2="${zeroX}" y2="${padT + chartH}" stroke="#334155" stroke-width="1.2"/>`;
  [-0.08, -0.04, 0, 0.04, 0.08].forEach(v => {
    const x = zeroX + (v / maxAbs) * (chartW / 2);
    lines += `<line x1="${x}" y1="${padT}" x2="${x}" y2="${padT + chartH}" stroke="#e2e8f0" stroke-dasharray="3,3"/>`;
    lines += `<text x="${x}" y="${padT + chartH + 15}" text-anchor="middle" font-size="10" fill="#64748b">${v >= 0 ? "+" : ""}${v.toFixed(2)}</text>`;
  });

  let rows = "";
  keys.forEach((k, i) => {
    const cy = padT + i * rowH + rowH / 2;
    rows += `<text x="${padL - 8}" y="${cy + 4}" text-anchor="end" font-size="11.5" font-weight="600" fill="#1e293b">${labels[i]}</text>`;
    const item = at[k] || {};
    const deltas = [
      { v: Number(item["Recall@5"] || 0) - Number(full["Recall@5"] || 0), c: "#3b82f6", dy: -10 },
      { v: Number(item["MRR@10"] || 0) - Number(full["MRR@10"] || 0), c: "#0ea5e9", dy: -2 },
      { v: Number(item["Neg_MisRate"] || 0) - Number(full["Neg_MisRate"] || 0), c: "#ef4444", dy: 6 },
    ];
    deltas.forEach(d => {
      const w = Math.min(Math.abs(d.v) / maxAbs, 1.0) * (chartW / 2);
      const x = d.v >= 0 ? zeroX : zeroX - w;
      if (w >= 1) {
        rows += `<rect x="${x}" y="${cy + d.dy}" width="${w}" height="7" rx="2" fill="${d.c}"/>`;
        const tx = d.v >= 0 ? x + w + 4 : x - 4;
        const anc = d.v >= 0 ? "start" : "end";
        rows += `<text x="${tx}" y="${cy + d.dy + 6.5}" text-anchor="${anc}" font-size="9" fill="#334155">${d.v >= 0 ? "+" : ""}${d.v.toFixed(3)}</text>`;
      }
    });
  });

  const legend = `
    <rect x="${padL}" y="${H - 18}" width="10" height="10" rx="2" fill="#3b82f6"/><text x="${padL + 14}" y="${H - 9}" font-size="10.5" fill="#475569">Δ Recall@5</text>
    <rect x="${padL + 98}" y="${H - 18}" width="10" height="10" rx="2" fill="#0ea5e9"/><text x="${padL + 112}" y="${H - 9}" font-size="10.5" fill="#475569">Δ MRR@10</text>
    <rect x="${padL + 194}" y="${H - 18}" width="10" height="10" rx="2" fill="#ef4444"/><text x="${padL + 208}" y="${H - 9}" font-size="10.5" fill="#475569">Δ 否定误判率（正值=该轨抑制误判）</text>
  `;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="auto">${lines}${rows}${legend}</svg>`;
}

async function loadBenchmark() {
  const resp = await fetch("/api/benchmark");
  const data = await resp.json();
  const bt = data.baselines_test || {};
  const at = data.ablations_test || {};
  const ours = bt["Ours-语义波弦"] || {};
  const b3 = bt["B3-余弦+Rerank"] || {};
  const nol3 = at["w/o L3验证器"] || {};

  document.getElementById("benchKpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Ours v1.1 · Test MRR@10</div><div class="kpi-value">${fmt(ours["MRR@10"], 4)}</div><div class="kpi-sub">较 v1.0 (+0.0400) · A/D 类双满分</div></div>
    <div class="kpi-card"><div class="kpi-label">Ours v1.1 · Test NDCG@5</div><div class="kpi-value">${fmt(ours["NDCG@5"], 4)}</div><div class="kpi-sub">较 v1.0 (+0.0423)</div></div>
    <div class="kpi-card"><div class="kpi-label">否定 / 例外误判率 ↓</div><div class="kpi-value">${(Number(ours["Neg_MisRate"] || 0) * 100).toFixed(1)}%</div><div class="kpi-sub">全场最低（B3 为 ${(Number(b3["Neg_MisRate"] || 0) * 100).toFixed(1)}%）</div></div>
    <div class="kpi-card"><div class="kpi-label">纯 L1+L2 Recall@10（无 L3）</div><div class="kpi-value">${fmt(nol3["Recall@10"], 4)}</div><div class="kpi-sub">仅 ${nol3["latency_p50_ms"]} ms 追平 B3 召回</div></div>
  `;

  document.getElementById("baselineChartWrap").innerHTML = renderBaselineSvg(bt);
  document.getElementById("ablationChartWrap").innerHTML = renderAblationSvg(ours, at);

  const order = [
    ...Object.entries(bt).map(([k, v]) => ({ k, v, hl: k === "Ours-语义波弦" })),
    ...Object.entries(at).map(([k, v]) => ({ k: "消融 · " + k, v, hl: false })),
  ];
  document.getElementById("benchTableBody").innerHTML = order.map(({ k, v, hl }) => `
    <tr class="${hl ? "row-highlight" : ""}">
      <td>${esc(k)}</td>
      <td class="num">${fmt(v["Recall@5"], 4)}</td>
      <td class="num">${fmt(v["Recall@10"], 4)}</td>
      <td class="num">${fmt(v["MRR@10"], 4)}</td>
      <td class="num">${fmt(v["NDCG@5"], 4)}</td>
      <td class="num">${fmt(v["Neg_MisRate"], 4)}</td>
      <td class="num">${v["latency_p50_ms"] ?? "—"}</td>
    </tr>
  `).join("");

  document.getElementById("casesList").innerHTML = (data.cases || []).map((c, idx) => {
    const tagCls = c.tag.includes("短板") ? "warn" : "win";
    const renderTop = (list) => list.map((h, i) => `
      <div class="case-mini-row">
        <strong>#${i + 1}</strong> 《${esc(h.law_title)}》 ${esc(h.article_no)}
        <span class="muted">(${fmt(h.score, 3)})</span>
        ${h.gold_rel >= 1 ? '<span class="gold-dot"> ★ 正解</span>' : ""}
        ${h.is_opposite ? '<span class="opp-dot"> ✕ 反极性干扰</span>' : ""}
      </div>
    `).join("");
    return `
      <div class="case-item ${idx === 0 ? "open" : ""}">
        <div class="case-summary" onclick="this.parentElement.classList.toggle('open')">
          <div>
            <span class="case-tag ${tagCls}">${esc(c.id)} · ${esc(c.tag)}</span>
            <strong>${esc(c.query)}</strong>
          </div>
          <span class="muted">Ours MRR ${fmt(c.ours.mrr, 2)} vs B3 ${fmt(c.b3.mrr, 2)} ▾</span>
        </div>
        <div class="case-body">
          <div class="muted">${esc(c.note)}</div>
          <div class="case-cols">
            <div class="case-mini-card">
              <h4>Ours 语义波弦（MRR=${fmt(c.ours.mrr, 2)}, NDCG@5=${fmt(c.ours.ndcg5, 2)}）</h4>
              ${renderTop(c.ours.top3)}
            </div>
            <div class="case-mini-card">
              <h4>B3 单点余弦 + Rerank（MRR=${fmt(c.b3.mrr, 2)}, NDCG@5=${fmt(c.b3.ndcg5, 2)}）</h4>
              ${renderTop(c.b3.top3)}
            </div>
          </div>
        </div>
      </div>
    `;
  }).join("");

  benchLoaded = true;
}

async function init() {
  // Health badge
  let verificationOnly = false;
  try {
    const h = await (await fetch("/api/health")).json();
    verificationOnly = h.status === "verification_only";
    document.getElementById("healthBadge").textContent = verificationOnly
      ? "规则核验可用 · 检索待建库"
      : `引擎就绪 · ${h.num_chunks.toLocaleString()} 条文块 · v${h.version}`;
  } catch {
    document.getElementById("healthBadge").textContent = "引擎连接失败";
  }

  // Tabs
  document.querySelectorAll(".nav-tab").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
      btn.classList.add("active");
      const tab = btn.dataset.tab;
      document.getElementById("tab-" + tab).classList.add("active");
      if (tab === "corpus" && !corpusLoaded) loadCorpus();
      if (tab === "benchmark" && !benchLoaded) loadBenchmark();
    });
  });

  // Mode toggle
  document.querySelectorAll(".seg-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      currentMode = btn.dataset.mode;
      if (document.getElementById("queryInput").value.trim()) runSearch();
    });
  });
  document.getElementById("modeWaveBtn").classList.remove("active");
  document.getElementById("modeCompareBtn").classList.add("active");

  // Preset chips
  const chipsWrap = document.getElementById("presetChips");
  PRESET_QUERIES.forEach(p => {
    const el = document.createElement("button");
    el.className = "chip";
    el.textContent = p.label;
    el.addEventListener("click", () => {
      document.getElementById("queryInput").value = p.q;
      currentMode = p.mode;
      document.getElementById("modeWaveBtn").classList.toggle("active", p.mode === "wave");
      document.getElementById("modeCompareBtn").classList.toggle("active", p.mode === "compare");
      runSearch();
    });
    chipsWrap.appendChild(el);
  });

  document.getElementById("searchBtn").addEventListener("click", runSearch);
  document.getElementById("queryInput").addEventListener("keydown", e => {
    if (e.key === "Enter") runSearch();
  });

  // Corpus filters & upload
  document.getElementById("corpusFilterInput").addEventListener("input", loadCorpus);
  document.getElementById("corpusCatSelect").addEventListener("change", loadCorpus);
  document.getElementById("uploadBtn").addEventListener("click", async () => {
    const input = document.getElementById("uploadInput");
    const fb = document.getElementById("uploadFeedback");
    if (!input.files || input.files.length === 0) {
      fb.textContent = "请先选择至少一个 .md 或 .txt 文件。";
      fb.classList.remove("hidden");
      return;
    }
    const fd = new FormData();
    for (const f of input.files) fd.append("files", f);
    const btn = document.getElementById("uploadBtn");
    btn.disabled = true;
    fb.textContent = "正在解析并增量编码入库，请稍候...";
    fb.classList.remove("hidden");
    try {
      const resp = await fetch("/api/upload", { method: "POST", body: fd });
      const res = await resp.json();
      if (!resp.ok) throw new Error(res.detail || "上传失败");
      fb.textContent = `入库完成：新增 ${res.added_files} 份文档（跳过重复 ${res.skipped_files} 份），新增 ${res.added_chunks} 个条文块，耗时 ${res.elapsed_sec} s；当前总计 ${res.total_files} 份 / ${res.total_chunks} 块。`;
      input.value = "";
      loadCorpus();
    } catch (err) {
      fb.textContent = "入库失败：" + err.message;
    } finally {
      btn.disabled = false;
    }
  });

  // Support ?tab=corpus or ?tab=benchmark deep-linking
  const urlTab = new URLSearchParams(window.location.search).get("tab");
  if (urlTab && ["search", "corpus", "benchmark"].includes(urlTab)) {
    const targetBtn = document.querySelector(`.nav-tab[data-tab="${urlTab}"]`);
    if (targetBtn) targetBtn.click();
  }
  if (verificationOnly) {
    const status = document.getElementById("searchStatus");
    status.textContent = "尚未建库。可以在资料测试台直接上传文件并检索原文。";
    status.classList.remove("hidden");
    return;
  }
  // Auto-run first preset on initial load so users immediately see live compare results
  document.getElementById("queryInput").value = PRESET_QUERIES[0].q;
  runSearch();
}

window.addEventListener("DOMContentLoaded", init);
