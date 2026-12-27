(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const offline = Boolean(globalThis.LAB_EXAMPLES);
  const paths = {
    search: "M20.5 20.5 16 16 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
    branch: "M6 8v8m0-8a3 3 0 1 0 0-6 3 3 0 1 0 0 6m0 8a3 3 0 1 0 0 6 3 3 0 1 0 0-6m12-8a3 3 0 1 0 0-6 3 3 0 1 0 0 6m0 0v1q0 4-4 4H9q-3 0-3 3",
    help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4.8 2.4Q12 12.4 12 14m0 3v.1",
    upload: "M12 16V3m-5 5 5-5 5 5M3 15v4q0 2 2 2h14q2 0 2-2v-4",
    download: "M12 3v13m-5-5 5 5 5-5M3 16v3q0 2 2 2h14q2 0 2-2v-3",
    doc: "M6 2h8l5 5v13q0 2-2 2H6q-2 0-2-2V4q0-2 2-2Zm8 0v6h5M8 12h7m-7 4h5",
    paste: "M9 4H6q-2 0-2 2v14q0 2 2 2h12q2 0 2-2V6q0-2-2-2h-3M9 2h6v4H9ZM8 11h8m-8 5h6",
    folder: "M4 5h5l2 2h9q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM2 10h20",
    shield: "M12 2 3 6q0 12 9 16 9-4 9-16ZM8 12l3 3 5-6",
    arrow: "M4 12h16m-6-6 6 6-6 6",
    close: "M6 6l12 12M18 6 6 18",
    scale: "M12 3v18M8 21h8M3 7l18-2M6 7 2 15h8ZM18 6l-4 8h8ZM2 15q4 5 8 0m4-1q4 5 8 0",
    try: "M6 3 20 12 6 21Z",
    spark: "M10 3q0 9 8 9-8 0-8 9 0-9-8-9 8 0 8-9ZM19 2v6m-3-3h6",
    edit: "M4 16 17 3l4 4L8 20l-5 1ZM14 6l4 4",
    ok: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7",
    alert: "M12 3 2 21h20ZM12 10v4m0 3v.2",
  };
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  const icon = name => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", paths[name]);
    svg.append(path);
    return svg;
  };
  function button(text, cls, click, symbol) {
    const b = el("button", cls, text);
    b.type = "button";
    b.onclick = click;
    if (symbol) b.prepend(icon(symbol));
    return b;
  }
  function row(...children) {
    const div = el("div", "row");
    div.append(...children);
    return div;
  }
  document.querySelectorAll("[data-i]").forEach(i => i.replaceWith(icon(i.dataset.i)));

  // 背景只使用静态几何曲线，不代表测量结果。
  function drawWave() {
    let parts = `<defs><pattern id="dots" width="15" height="15" patternUnits="userSpaceOnUse"><circle r="1" cx="1" cy="1" fill="#78b6b0" opacity=".33"/></pattern><linearGradient id="sea"><stop stop-color="#78bace"/><stop offset=".55" stop-color="#00a393"/><stop offset="1" stop-color="#37a3c3"/></linearGradient></defs><rect y="13" width="780" height="130" fill="url(#dots)"/>`;
    for (let i = 0; i < 32; i++) {
      const k = i / 31;
      parts += `<path fill="none" d="M0 92 C100 92 131 ${52+63*k} 223 ${81+12*k} S350 ${144-151*k} 454 ${78+8*k} S550 ${9+163*k} 639 ${77-27*k} S746 85 790 64" stroke="url(#sea)" stroke-width="1.1" opacity="${.32+.23*k}"/>`;
    }
    $("wave").innerHTML = parts;
  }
  drawWave();
  $("runtime").textContent = offline ? "离线模式" : "服务模式";
  $("privacy").textContent = offline ? "资料仅在本地浏览器中处理，刷新页面后清空。" : "文档仅在浏览器内检索。核验时，JSON 将发送至本服务处理。";

  const docs = [];
  let nextId = 0, active = null, mode = "search", revision = 0, busy = false;
  const view = $("view"), query = $("query");
  const materials = () => docs.filter(d => !d.json);
  const find = id => docs.find(d => d.id === id);
  const current = () => find(active);
  const short = s => s.length > 60 ? s.slice(0, 57) + "…" : s;
  function notify(message = "", error = false) {
    $("notice").textContent = message;
    $("notice").hidden = !message;
    $("notice").classList.toggle("error", error);
  }
  function openModal(title, ...nodes) {
    $("modalTitle").textContent = title;
    $("modalBody").replaceChildren(...nodes);
    $("dialog").showModal();
    $("dialog").scrollTop = 0;
  }
  const close = () => $("dialog").close();
  $("close").onclick = close;
  $("dialog").onclick = e => {
    if (e.target === $("dialog")) close();
  };
  function save(name, text) {
    const a = el("a");
    a.href = URL.createObjectURL(new Blob([text], {type: "application/json"}));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  function highlight(target, text, terms) {
    if (!terms?.length) { target.textContent = text; return; }
    const regex = new RegExp(terms.map(t => {
      const pattern = t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      if (/^[a-z]/i.test(t)) return "(?<![a-z0-9_])" + pattern + "(?![a-z0-9_])";
      if (/^[0-9０-９−-]/.test(t)) {
        return "(?<![0-9０-９−-])(?<![0-9０-９][,.．，])" + pattern + "(?![0-9０-９]|[.．][0-9０-９])";
      }
      return pattern;
    }).join("|"), "gi");
    let pos = 0;
    for (const match of text.matchAll(regex)) {
      target.append(text.slice(pos, match.index), el("mark", "", match[0]));
      pos = match.index + match[0].length;
    }
    target.append(text.slice(pos));
  }
  function preview(doc, hit) {
    const pre = el("pre", "source");
    if (!hit) pre.textContent = doc.text;
    else {
      const lines = doc.text.split(/\r\n?|\n/);
      const line = lines[hit.line - 1];
      pre.append(lines.slice(0, hit.line - 1).join("\n") + "\n");
      const spot = el("span");
      const offset = line.indexOf(hit.text);
      pre.append(line.slice(0, offset));
      highlight(spot, hit.text, hit.terms);
      pre.append(spot, line.slice(offset + hit.text.length), "\n" + lines.slice(hit.line).join("\n"));
      requestAnimationFrame(() => spot.scrollIntoView({block:"center"}));
    }
    openModal(doc.name, pre, el("small", "", hit ? `提取文本第 ${hit.line} 行 · 高亮为命中词` : "文档提取文本"));
  }
  function editor(doc) {
    const area = el("textarea");
    area.setAttribute("aria-label", doc ? "请求 JSON" : "粘贴内容");
    area.placeholder = "在此粘贴资料正文，或粘贴一份完整的 v3.1 JSON 请求…";
    area.value = doc?.text || "";
    const foot = el("div", "actions");
    const error = el("p");
    const json = el("input");
    json.type = "checkbox";
    json.checked = doc?.json ?? mode === "check";
    if (!doc) {
      const label = el("label", "actions");
      label.append(json, "作为 JSON 核验");
      foot.append(label);
    }
    const submit = button(doc ? "保存并核验" : "添加资料", "primary", () => {
      const text = area.value;
      if (!text.trim()) { error.textContent = "请先填写内容。"; return; }
      if (new Blob([text]).size > (json.checked ? 1 : 10)*1048576) {
        error.textContent = "内容太长，请分段添加。"; return;
      }
      try {
        const target = doc || add(`粘贴资料 ${nextId+1}.${json.checked ? "json" : "txt"}`, text, json.checked);
        target.text = text;
        delete target.trial;
        delete target.sample;
        close();
        notify();
        scope = 0;
        select(target);
      } catch (err) { error.textContent = err.message; }
    });
    if (doc) foot.append(button("下载请求", "outline", () => save(doc.name, area.value), "download"));
    foot.append(submit);
    openModal(doc ? "编辑核验请求" : "粘贴文本", area, error, foot);
    area.focus();
  }

  function add(name, text, json) {
    const existing = docs.find(d => d.name === name && d.text === text);
    if (existing) return existing;
    if (docs.length >= 20 || docs.reduce((n, d) => n + d.text.length, text.length) > 6000000)
      throw new Error("最多保留 20 份资料，合计 600 万字符。请移除一些资料。");
    const doc = {id: ++nextId, name, text, json};
    docs.push(doc);
    return doc;
  }
  function library() {
    $("count").textContent = docs.length;
    $("clear").hidden = !docs.length;
    const list = $("library");
    list.replaceChildren();
    docs.forEach(doc => {
      const item = el("div", "file" + (doc.id === active ? " active" : ""));
      const mark = el("span", "tag" + (doc.json ? " blue" : ""));
      mark.append(icon(doc.json ? "branch" : "doc"));
      const text = el("div", "min");
      text.append(el("b", "", doc.name), el("small", "", doc.json ? "JSON · 核验请求" : `${doc.text.length.toLocaleString()} 字符`));
      const pick = button("", "", () => doc.json ? select(doc) : preview(doc));
      pick.append(mark, text);
      pick.title = doc.name;
      const remove = button("", "square", () => {
        docs.splice(docs.indexOf(doc), 1);
        notify();
        if (active === doc.id) active = null;
        switchMode(mode);
      }, "close");
      remove.setAttribute("aria-label", "移除 " + doc.name);
      item.append(pick, remove);
      list.append(item);
    });
  }
  function select(doc) {
    active = doc.id;
    switchMode(doc.json ? "check" : "search");
    if (!doc.json && !query.value.trim()) query.focus({preventScroll:true});
    if (matchMedia("(max-width:740px)").matches) document.querySelector(".desk").scrollIntoView({block:"start"});
  }
  function switchMode(next) {
    revision++;
    mode = next;
    const search = next === "search";
    if (!current() || current().json === search) active = docs.find(d => d.json !== search)?.id ?? null;
    $("queryForm").hidden = !search;
    $("verifyTools").hidden = search || Boolean(current());
    $("searchMode").setAttribute("aria-pressed", search);
    $("checkMode").setAttribute("aria-pressed", !search);
    library();
    if (search) renderSearch();
    else if (current()) verify(current());
    else examples(true);
  }
  async function importFiles(files) {
    if (!files.length) return;
    if (busy) { notify("正在读取文件，请稍后再添加。"); return; }
    const controls = [$("clear"), $("drop"), $("jsonUpload"), $("paste")];
    busy = true;
    controls.forEach(b => b.disabled = true);
    const bad = [];
    let last;
    for (const file of files) {
      notify("读取中 · " + short(file.name));
      try {
        const text = await readMaterial(file);
        last = add(file.name, text, /\.json$/i.test(file.name));
      } catch (err) { bad.push(short(file.name) + "\n" + short(err.message || "无法读取这个文件")); }
    }
    busy = false;
    controls.forEach(b => b.disabled = false);
    notify(bad.join("\n"), bad.length > 0);
    if (last) { scope = 0; select(last); }
  }
  function picker(json) {
    $("files").accept = json ? ".json" : ".pdf,.docx,.md,.txt,.json";
    $("files").click();
  }
  $("drop").onclick = () => picker(false);
  $("jsonUpload").onclick = () => picker(true);
  $("files").onchange = e => { importFiles([...e.target.files]); e.target.value = ""; };
  document.ondragover = e => { e.preventDefault(); document.body.classList.add("drag"); };
  document.ondragleave = e => { if (!e.relatedTarget) document.body.classList.remove("drag"); };
  document.ondrop = e => {
    e.preventDefault();
    document.body.classList.remove("drag");
    importFiles([...e.dataTransfer.files]);
  };
  $("paste").onclick = () => editor();
  $("clear").onclick = () => {
    const actions = el("div", "actions");
    actions.append(button("取消", "outline", close), button("清空资料", "primary", () => {
      docs.length = 0;
      active = null;
      query.value = "";
      notify();
      close();
      switchMode("search");
    }));
    openModal("清空资料", el("p", "", "将清空本页所有资料和结果。原始文件不受影响。"), actions);
  };
  $("searchMode").onclick = () => switchMode("search");
  $("checkMode").onclick = () => switchMode("check");

  const law = `《中华人民共和国民法典》节选
第五百八十五条　【违约金】当事人可以约定一方违约时应当根据违约情况向对方支付一定数额的违约金，也可以约定因违约产生的损失赔偿额的计算方法。
第五百八十六条　【定金担保】当事人可以约定一方向对方给付定金作为债权的担保。定金合同自实际交付定金时成立。
定金的数额由当事人约定；但是，不得超过主合同标的额的百分之二十，超过部分不产生定金的效力。实际交付的定金数额多于或者少于约定数额的，视为变更约定的定金数额。
第五百八十七条　【定金罚则】债务人履行债务的，定金应当抵作价款或者收回。给付定金的一方不履行债务或者履行债务不符合约定，致使不能实现合同目的的，无权请求返还定金；收受定金的一方不履行债务或者履行债务不符合约定，致使不能实现合同目的的，应当双倍返还定金。
第五百八十八条　【违约金与定金竞合时的责任】当事人既约定违约金，又约定定金的，一方违约时，对方可以选择适用违约金或者定金条款。`;
  const presets = {
    law: ["民法典条文检索", "从法规节选中查找定金比例上限", "doc", ""],
    amount: ["定金比例核验", "主合同 100 万元，实交 200,000.01 元，是否超限？", "scale", "blue"],
    conflict: ["冲突证据识别", "同一时刻的两份温度记录，结论是否一致？", "branch", "amber"],
    room: ["温度边界", "非检修日恰好达到 26℃，是否触发排风规则？", "doc", ""],
    partial: ["缺失条件", "去掉检修记录，还需要补充哪些信息？", "help", "violet"],
    bundles: ["证据组合", "将同一份记录中的温度和检修状态一起判断", "paste", "blue"],
  };
  async function requestSample(key) {
    if (offline) return globalThis.LAB_EXAMPLES[key];
    const res = await fetch("/api/lab/examples/" + key);
    if (!res.ok) throw new Error("未能获取示例，请检查服务。");
    return res.text();
  }
  async function loadSample(key) {
    notify();
    try {
      if (key === "law") {
        const doc = add("中华人民共和国民法典（节选）.txt", law, false);
        query.value = "定金比例是多少";
        scope = doc.id;
        select(doc);
      } else {
        const token = ++revision;
        const data = await requestSample(key);
        if (token !== revision) return;
        const demo = add(presets[key][0] + ".json", data, true);
        demo.sample = key;
        delete demo.trial;
        select(demo);
      }
    } catch (err) { notify(err.message, true); }
  }
  $("template").onclick = async () => {
    try { save("核验模板.json", await requestSample("room")); }
    catch (err) { notify(err.message, true); }
  };
  function examples(check = false) {
    view.replaceChildren();
    const head = el("h3", "", check ? "核验示例" : "快速体验");
    head.prepend(icon("spark"));
    const list = el("div", "samples");
    const keys = check ? ["amount", "conflict", "room", "partial", "bundles"] : ["law", "amount", "conflict"];
    for (const key of keys) {
      const [title, description, symbol, tone] = presets[key];
      const b = button("", "sample", () => loadSample(key));
      const tag = el("span", "tag " + tone);
      tag.append(icon(symbol));
      const content = el("div");
      content.append(el("strong", "", title), el("small", "", description));
      b.append(tag, content, icon("arrow"));
      list.append(b);
    }
    view.append(row(head, el("span", "small", "点击示例直接运行")), list);
  }
  let scope = 0;
  function renderSearch() {
    const sources = materials();
    if (!sources.some(doc => doc.id === scope)) scope = 0;
    const list = scope ? [find(scope)] : sources;
    if (!list.length) { examples(); return; }
    const q = query.value.trim();
    const hits = q ? searchPassages(list, q, 15) : [];
    const heading = q ? `相关段落 · ${hits.length}` : "已读取的文档";
    view.replaceChildren(row(el("h3", "", heading), el("small", "", q ? `搜索 ${list.length} 份资料 · 最多 15 条` : "输入关键词开始检索")));
    if (sources.length > 1) {
      const filter = el("select", "scope");
      filter.setAttribute("aria-label", "检索范围");
      filter.add(new Option("全部文档", "0"));
      for (const doc of sources) filter.add(new Option(doc.name, doc.id));
      filter.value = String(scope);
      filter.onchange = () => { scope = Number(filter.value); renderSearch(); };
      view.firstChild.lastChild.replaceWith(filter);
    }
    if (q && !hits.length) {
      view.append(el("p", "warn", "未找到匹配的段落。试试原文中的关键词，或点击资料名称核对提取内容。"));
    }
    for (const hit of q ? hits : list) {
      const doc = find(hit.id);
      const b = button("", "hit", () => preview(doc, q ? hit : null));
      const title = row(el("b", "", doc.name), el("span", "", q ? `第 ${hit.line} 行 ↗` : "查看全文 ↗"));
      title.classList.add("title");
      const excerpt = el("p");
      highlight(excerpt, q ? hit.text : doc.text.slice(0, 180) + (doc.text.length > 180 ? "…" : ""), hit.terms);
      b.append(title, excerpt);
      view.append(b);
    }
  }
  $("queryForm").onsubmit = e => {
    e.preventDefault();
    clearTimeout(debounce);
    if (!materials().length) {
      notify("先上传文档、粘贴文本，或点击下方示例。");
      return;
    }
    notify();
    renderSearch();
  };
  let debounce;
  query.oninput = () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      if (mode === "search" && materials().length) renderSearch();
    }, 320);
  };

  const verdicts = {
    SUPPORT: ["支持", "每个相容分支都满足这条规则。", "ok"],
    REFUTE: ["反驳", "每个相容分支都不满足这条规则。", "close"],
    UNKNOWN: ["未知", "有分支缺少关键事实，暂时不能确定答案。", "help"],
    CONFLICT: ["冲突", "有证据支持命题，也有证据反驳命题。", "alert"]
  };
  function displayValue(value, unit) {
    if (!Number.isSafeInteger(value)) return "请看原始请求";
    if (unit === "bool") return value ? "是" : "否";
    if (unit === "person") return value + " 人";
    const scale = unit === "fen" ? 2 : 1;
    const digits = String(Math.abs(value)).padStart(scale + 1, "0");
    const fraction = digits.slice(-scale).replace(/0+$/, "");
    return (value < 0 ? "−" : "") + digits.slice(0,-scale)
      + (fraction ? "." + fraction : "") + (unit === "fen" ? " 元" : "℃");
  }
  function fieldName(key, sample) {
    if (!sample) return key;
    const labels = {m:"检修", x:"读数", M:"主合同金额", D:"实交定金"};
    return Object.hasOwn(labels, key) ? labels[key] : key;
  }
  // 只在核验器接受原始请求后构造预览。大整数禁止在浏览器内改写或舍入。
  function showFacts(doc, data, actions) {
    let safe = true;
    const source = JSON.parse(doc.text, (_, v) => {
      if (typeof v === "number" && !Number.isSafeInteger(v)) safe = false;
      return v;
    });
    const request = doc.trial ? JSON.parse(doc.trial) : source;
    const activeIds = new Set(data.active);
    const visible = request.facts.filter(f => activeIds.has(f.id));
    const names = k => fieldName(k, doc.sample);
    const group = el("section", "facts");
    if (doc.sample) {
      const question = doc.sample === "amount" ? "实交定金是否超过主合同金额的 20%？" :
        "甲室值班员是否须启动排风？非检修日达到 26℃ 即触发。";
      group.append(el("p", "", question));
    }
    if (visible.length && data.rules.length === 1) {
      for (const fact of visible.slice(0, 12)) {
        const values = Object.entries(fact.values).slice(0, 12).map(([k, item]) =>
          names(k) + " " + displayValue(item.value, item.unit));
        const line = el("div");
        line.append(el("b", "", fact.id), "　" + values.join(" · "));
        group.append(line);
      }
      if (visible.length > 12) group.append(el("small", "", "部分记录已折叠，完整内容见原始请求。"));
    }
    if (group.childElementCount) view.append(group);
    if (doc.trial) {
      const note = el("span", "sub", "正在使用模拟值");
      view.append(row(note, button("还原原始请求", "text", () => { delete doc.trial; select(doc); })));
    }
    const total = source.facts.reduce((n,f) => n + Object.keys(f.values).length, 0);
    if (safe && total > 0 && total <= 32 && Object.values(source.fields).every(f => f.domain.length <= 200)) {
      actions.prepend(button("调整事实", "outline", () => {
        const box = el("div");
        const checks = [];
        for (const fact of source.facts) {
          const current = request.facts.find(f => f.id === fact.id);
          const label = el("label", "use");
          const checkbox = el("input");
          checkbox.type = "checkbox";
          checkbox.checked = Boolean(current);
          label.append(checkbox, "采用记录 " + fact.id);
          box.append(label);
          checks.push(checkbox);
          for (const [key, item] of Object.entries(fact.values)) {
            const options = el("select");
            for (const val of source.fields[key].domain)
              options.add(new Option(displayValue(val, item.unit), String(val)));
            options.value = String(current?.values[key].value ?? item.value);
            options.onchange = () => { checkbox.checked = true; };
            const line = el("label", "change");
            line.append(names(key), options);
            box.append(line);
          }
        }
        const foot = el("div", "actions");
        foot.append(button("运行模拟", "primary", () => {
          const draft = JSON.parse(doc.text);
          const inputs = [...box.querySelectorAll("select")];
          for (const fact of draft.facts) {
            for (const item of Object.values(fact.values)) item.value = Number(inputs.shift().value);
          }
          draft.facts = draft.facts.filter((_, i) => checks[i].checked);
          draft.query.complete = false;
          doc.trial = JSON.stringify(draft);
          close();
          select(doc);
        }));
        openModal("调整事实", el("p", "", "切换已声明的取值，或取消勾选以移除整条记录。模拟只用于对照，原始请求保留。"), box, foot);
      }));
    }
  }

  function results(data, doc, actions) {
    const [label, summary, symbol] = verdicts[data.status];
    const block = el("div", "result " + data.status);
    const status = el("div", "status");
    status.append(icon(symbol), el("strong", "", label), el("small", "", data.status));
    const reason = data.reason === "NO_VERSION" ? "当前范围与时间内没有可用的规则版本。" :
      data.reason === "MULTI_VERSION" ? "多个规则版本同时适用，需要先确定版本。" : summary;
    block.append(status, el("p", "", reason));
    if (!data.eligible && ["SUPPORT","REFUTE"].includes(data.status)) {
      block.append(el("p", "", "仅限当前材料。来源范围尚未确认完整。"));
    }
    view.append(block);
    showFacts(doc, data, actions);
    for (const [title, list, fmt] of [
      ["证据分支", data.branches, b => {
        const hint = b.needs.length ? "　需补查 " + b.needs.map(k => fieldName(k, doc.sample)).join("、") : "";
        return [{T:"成立",F:"不成立","?":"待确认"}[b.value], (b.facts.join(" + ") || "无事实记录") + hint];
      }],
      ["支持路径", data.positive, ids => ["依据", ids.join(" + ")]],
      ["反驳路径", data.negative, ids => ["依据", ids.join(" + ")]]
    ]) {
      if (!list.length) continue;
      view.append(el("h3", "section", title + " · " + list.length));
      for (const item of list.slice(0, 20)) {
        const [name, value] = fmt(item);
        const p = el("div", "detail");
        p.append(el("strong", "", name), value);
        view.append(p);
      }
      if (list.length > 20) view.append(el("small", "", "仅展示前 20 条，下载结果可查看全部。"));
    }
    const raw = JSON.stringify(data, null, 2);
    const details = el("details");
    details.append(el("summary", "", "查看完整结果 JSON"), el("pre", "", raw));
    view.append(details, button("下载结果", "outline full", () => save(doc.trial ? "模拟结果.json" : "核验结果.json", raw), "download"));
  }
  async function verify(doc) {
    const token = revision;
    const actions = el("div", "actions");
    actions.append(button("编辑请求", "outline", () => editor(doc), "edit"),
      button("重新核验", "primary", () => select(doc), "try"),
      button("更多示例", "text", () => {
        revision++;
        active = null;
        library();
        $("verifyTools").hidden = false;
        examples(true);
      }));
    const title = el("h3", "", doc.name);
    title.style.overflowWrap = "anywhere";

    const pending = el("p", "intro", "正在核验…");
    view.replaceChildren(title, actions, pending);
    try {
      let data;
      if (offline) {
        data = verifyOffline(doc.trial || doc.text);
      } else {
        const res = await fetch("/api/verify", {
          method: "POST", headers: {"Content-Type":"application/json"}, body: doc.trial || doc.text
        });
        data = await res.json();
        if (!res.ok) throw new Error(data.detail?.message || "核验服务无法处理请求。");
      }
      if (revision !== token) return;
      pending.remove();
      results(data, doc, actions);
    } catch (err) {
      if (revision !== token) return;
      pending.remove();
      if (doc.trial) {
        actions.append(button("还原原始请求", "text", () => { delete doc.trial; select(doc); }));
      }
      view.append(el("div", "warn", "未能执行核验。请检查 v3.1 请求或编辑后重试。\n" + short(err.message)));
    }
  }

  $("help").onclick = () => {
    const parts = [
      ["原文检索", "上传 PDF、DOCX、TXT、MD，或粘贴文字。输入关键词或问题，再点击相关段落查看原文。按词语和短语匹配排序，结果只展示原文。"],
      ["规则核验", "使用带有 query、fields、rules、facts 的 v3.1 JSON 请求。下载模板或点击示例，用“调整事实”模拟更改或移除证据。支持、反驳、未知和冲突均基于该请求中给出的条件。"],
      ["文件限制", "最多 20 份资料，共 600 万字符。单份文档最多 10 MiB，JSON 最多 1 MiB。PDF 最多 200 页，只读取文字层，图片中的文字需先做 OCR。DOCX 仅读取正文。刷新页面将清空所有资料。"],
      ["数据处理", offline ? "此页面可离线使用，文件不会离开浏览器。离线核验最多支持 10 条有效事实，较大请求请使用项目服务。" : "普通文档在浏览器中处理，JSON 会发送给本服务的核验接口。请勿上传未经授权的材料。"]
    ];
    const info = el("div");
    for (const [heading, description] of parts) info.append(el("h3", "", heading), el("p", "", description));
    if (offline) {
      const license = el("details");
      license.append(el("summary", "", "PDF.js 和字库许可"), el("pre", "", globalThis.PDF_LICENSE));
      info.append(license);
    } else {
      const link = el("a", "", "PDF.js 和字库许可");
      link.href = "/static/lab-libs/LICENSE";
      info.append(link);
    }
    openModal("使用帮助", info);
  };
  switchMode("search");
})();
