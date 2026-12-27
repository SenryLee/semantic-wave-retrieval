/* v3.1 离线小样例核验器。保持零依赖，以便直接嵌入可下载的 HTML。 */
(() => {
  "use strict";

  const check = (ok, message) => { if (!ok) throw new Error(message); };
  const integer = value => typeof value === "bigint";
  const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

  // JSON.parse 会覆盖重复键并先将整数舍入为浮点数，因此仅用它解码单个字符串。
  function parse(text) {
    check(typeof text === "string", "需要 JSON 文本");
    check(text.length <= 1048576 && new TextEncoder().encode(text).length <= 1048576,
      "离线请求最多 1 MiB");
    let pos = 0;
    let nodes = 0;
    const space = () => { while (/[ \n\t\r]/.test(text[pos])) pos++; };
    const invalid = () => { throw new Error("JSON 格式错误，位置 " + (pos + 1)); };

    function string() {
      const start = pos;
      if (text[pos++] !== '"') invalid();
      while (pos < text.length && text[pos] !== '"') {
        if (text[pos] === "\\") pos++;
        pos++;
      }
      if (pos >= text.length) invalid();
      let value;
      try { value = JSON.parse(text.slice(start, ++pos)); } catch { invalid(); }
      check(!/[\ud800-\udfff]/u.test(value), "字符串包含无效 Unicode 字符");
      return value;
    }

    const primitive = /true|false|null|-?(?:0|[1-9][0-9]*)/y;
    function read(depth) {
      check(depth <= 40 && ++nodes <= 100000, "JSON 嵌套过深或节点过多");
      space();
      const ch = text[pos];
      if (ch === '"') return string();
      if (ch === "{" || ch === "[") {
        pos++;
        const map = ch === "{";
        const result = map ? Object.create(null) : [];
        const close = map ? "}" : "]";
        space();
        if (text[pos] !== close) {
          while (true) {
            if (map) {
              const key = string();
              check(!has(result, key), "JSON 对象中有重复键");
              space();
              if (text[pos++] !== ":") invalid();
              result[key] = read(depth + 1);
            } else {
              result.push(read(depth + 1));
            }
            space();
            if (text[pos] === close) break;
            if (text[pos++] !== ",") invalid();
            space();
          }
        }
        pos++;
        return result;
      }
      primitive.lastIndex = pos;
      const token = primitive.exec(text);
      if (!token) invalid();
      pos = primitive.lastIndex;
      if (token[0] === "null") return null;
      if (token[0] === "true" || token[0] === "false") return token[0] === "true";
      check(!/[.Ee]/.test(text[pos] || ""), "仅支持整数，禁止小数和指数记法");
      check(token[0].replace("-", "").length <= 128, "离线整数最多 128 位");
      return BigInt(token[0]);
    }

    const data = read(0);
    space();
    if (pos !== text.length) invalid();
    return data;
  }

  function shape(obj, names, path) {
    check(object(obj) && Object.keys(obj).length === names.length && names.every(k => has(obj, k)),
      path + " 的字段不符，应包含 " + names.join("、"));
  }

  function identifier(value, path) {
    check(typeof value === "string" && value && !/[\p{White_Space}\x1c-\x1f]/u.test(value),
      path + " 必须为不含空白的标识");
    check(value.length <= 512 && Array.from(value).length <= 256, "离线标识最多 256 个字符");
  }

  function entries(value, path) {
    check(object(value) && Object.keys(value).length, path + " 必须是非空对象");
    const pairs = Object.entries(value);
    for (const [name] of pairs) identifier(name, path);
    return pairs;
  }

  const ops = new Map([
    ["<", (a, b) => a < b], ["<=", (a, b) => a <= b], ["==", (a, b) => a === b],
    [">=", (a, b) => a >= b], [">", (a, b) => a > b],
  ]);

  function compile(rule, actor, fields) {
    const names = new Set();
    let cost = 0;
    function visit(expr) {
      cost++;
      check(object(expr), "规则节点必须是对象");
      if (has(expr, "terms")) {
        shape(expr, ["terms", "op", "unit", "rhs"], "比较条件");
        check(integer(expr.rhs) && ops.has(expr.op), "比较符或右侧整数无效");
        const compare = ops.get(expr.op);
        const terms = entries(expr.terms, "terms");
        cost += terms.length;
        for (const [k, c] of terms) {
          check(fields[k] && fields[k].unit === expr.unit, "比较字段未声明或单位不符");
          check(integer(c) && c !== 0n, "比较系数必须为非零整数");
          names.add(k);
        }
        return world => {
          let sum = 0n;
          for (const [k, c] of terms) sum += c * world[k];
          return compare(sum, expr.rhs);
        };
      }
      const keys = Object.keys(expr);
      check(keys.length === 1, "每个规则节点只能包含一种运算");
      const op = keys[0];
      if (op === "actor") {
        identifier(expr.actor, "规则主体");
        return () => actor === expr.actor;
      }
      if (op === "not") {
        const child = visit(expr.not);
        return world => !child(world);
      }
      check((op === "all" || op === "any") && Array.isArray(expr[op]) && expr[op].length,
        "规则需使用 actor、比较条件、not 或非空的 all、any");
      const children = expr[op].map(visit);
      return op === "all" ? world => children.every(f => f(world)) : world => children.some(f => f(world));
    }
    const holds = visit(rule.expr);
    return { id: rule.id, names: [...names].sort(codepoints), holds, cost };
  }

  // 与 Python 的 Unicode 码点序一致，包含补充平面字符。
  function codepoints(a, b) {
    for (let i = 0; i < Math.min(a.length, b.length); i++) {
      const diff = a.codePointAt(i) - b.codePointAt(i);
      if (diff) return diff;
    }
    return a.length - b.length;
  }

  function prepare(data) {
    shape(data, ["spec", "query", "fields", "rules", "facts"], "请求");
    check(data.spec === "3.1", "仅支持 spec 为字符串 3.1 的请求");
    const { query: q, fields, rules, facts } = data;
    shape(q, ["rule", "scope", "actor", "valid", "asof", "complete"], "query");
    for (const k of ["rule", "scope", "actor"]) identifier(q[k], "query." + k);
    check(integer(q.valid) && integer(q.asof), "查询的 valid、asof 必须为整数");
    check(typeof q.complete === "boolean", "complete 必须为布尔值");
    const domains = new Map();
    for (const [k, field] of entries(fields, "fields")) {
      shape(field, ["unit", "domain"], "fields." + k);
      check(["dC", "bool", "fen", "person"].includes(field.unit), "字段单位无效");
      check(Array.isArray(field.domain) && field.domain.length && field.domain.every(integer),
        "字段值域必须为非空整数数组");
      const domain = new Set(field.domain);
      check(domain.size === field.domain.length, "字段值域不能重复");
      check(field.unit !== "bool" || (domain.size === 2 && domain.has(0n) && domain.has(1n)),
        "布尔字段的值域必须恰为 0 与 1");
      domains.set(k, domain);
    }
    check(domains.size <= 64, "离线核验最多支持 64 个字段");

    const seen = new Set();
    const selected = [];
    const active = [];
    function inside(period, t) {
      check(Array.isArray(period) && period.length === 2 && integer(period[0]) &&
        (period[1] === null || (integer(period[1]) && period[0] < period[1])),
        "valid、known 必须为非空的左闭右开区间");
      return period[0] <= t && (period[1] === null || t < period[1]);
    }
    for (const [kind, rows] of [["rules", rules], ["facts", facts]]) {
      check(Array.isArray(rows), kind + " 必须为数组");
      const rule = kind === "rules";
      const keys = ["id", "scope", "source", "valid", "known", ...(rule ? ["rule", "expr"] : ["values"])];
      for (const row of rows) {
        shape(row, keys, kind + " 记录");
        identifier(row.id, "记录 id");
        identifier(row.scope, "记录 scope");
        check(!seen.has(row.id), "规则与事实的 id 不能重复");
        seen.add(row.id);
        const src = row.source;
        shape(src, ["doc", "rev", "start", "end"], "source");
        identifier(src.doc, "文档标识");
        identifier(src.rev, "文档版本");
        check(integer(src.start) && integer(src.end) && src.start >= 0n && src.start < src.end,
          "原文区间应满足 0 ≤ start < end");
        // 当前不可见的记录也必须完整校验，避免逻辑短路跳过另一条时间轴。
        const valid = inside(row.valid, q.valid);
        const known = inside(row.known, q.asof);
        const visible = valid && known && row.scope === q.scope;
        if (rule) {
          identifier(row.rule, "规则族");
          const compiled = compile(row, q.actor, fields);
          if (visible && row.rule === q.rule) selected.push(compiled);
        } else {
          const values = entries(row.values, "values");
          for (const [k, item] of values) {
            shape(item, ["unit", "value"], "values." + k);
            check(domains.has(k) && fields[k].unit === item.unit && domains.get(k).has(item.value),
              "事实字段未声明、单位不符或观测值超出值域");
          }
          if (visible) active.push({ id: row.id, values });
        }
      }
    }
    active.sort((a, b) => codepoints(a.id, b.id));
    return { selected, active, fields, complete: q.complete };
  }

  // 每次只赋值一次，整棵表达式共享该情境。相邻取值出现翻转即标记缺项。
  function classify(rule, fields, world) {
    const free = rule.names.filter(k => !has(world, k));
    const size = free.reduce((n, k) => n * fields[k].domain.length, 1);
    const outcomes = new Uint8Array(size);
    let index = 0;
    function expand(i) {
      if (i === free.length) {
        outcomes[index++] = Number(rule.holds(world));
        return;
      }
      const k = free[i];
      for (const v of fields[k].domain) {
        world[k] = v;
        expand(i + 1);
      }
    }
    expand(0);
    if (!outcomes.includes(0)) return { value: "T", needs: [] };
    if (!outcomes.includes(1)) return { value: "F", needs: [] };
    let stride = size;
    const needs = free.filter(k => {
      const block = stride;
      stride /= fields[k].domain.length;
      for (let start = 0; start < size; start += block) {
        for (let i = start; i < start + block - stride; i++) {
          if (outcomes[i] !== outcomes[i + stride]) return true;
        }
      }
      return false;
    });
    return { value: "?", needs };
  }

  function byPath(a, b) {
    if (a.facts.length !== b.facts.length) return a.facts.length - b.facts.length;
    for (let i = 0; i < a.facts.length; i++) {
      const diff = codepoints(a.facts[i], b.facts[i]);
      if (diff) return diff;
    }
    return 0;
  }

  globalThis.verifyOffline = function verifyOffline(rawString) {
    const { selected, active, fields, complete } = prepare(parse(rawString));
    const out = {
      spec: "3.1", status: "UNKNOWN", reason: selected.length ? "MULTI_VERSION" : "NO_VERSION",
      rules: selected.map(r => r.id).sort(codepoints), active: active.map(r => r.id),
      branches: [], positive: [], negative: [], eligible: false,
    };
    if (selected.length !== 1) return out;
    const rule = selected[0];
    check(active.length <= 10, "离线核验最多支持 10 条有效事实");
    const count = 1 << active.length;
    const bound = rule.names.reduce((n, k) => n * fields[k].domain.length, count);
    check(bound <= 200000 && bound * (rule.cost + rule.names.length) <= 4000000,
      "离线补全规模超限，请缩小值域或使用项目内的 Python 核验器");

    // 在小域枚举整条证据的子集。任何共享字段不一致都排除该组合。
    const groups = new Map();
    for (let mask = 0; mask < count; mask++) {
      const facts = [];
      const world = Object.create(null);
      const compatible = active.every((row, j) => {
        if (!(mask & (1 << j))) return true;
        facts.push(row.id);
        for (const [k, item] of row.values) {
          if (has(world, k) && world[k] !== item.value) return false;
          world[k] = item.value;
        }
        return true;
      });
      if (compatible) groups.set(mask, { facts, ...classify(rule, fields, world) });
    }
    // 相容性对删除封闭，确定结论对相容扩张封闭。极大与极小都只需检查一项变化。
    for (const [mask, group] of [...groups].sort((a, b) => byPath(a[1], b[1]))) {
      if (!active.some((_, j) => !(mask & (1 << j)) && groups.has(mask | (1 << j)))) {
        out.branches.push(group);
      }
      if (group.value === "?") continue;
      const redundant = active.some((_, j) =>
        (mask & (1 << j)) && groups.get(mask ^ (1 << j)).value === group.value);
      if (!redundant) {
        const proofs = group.value === "T" ? out.positive : out.negative;
        proofs.push([rule.id, ...group.facts]);
      }
    }
    const signs = new Set(out.branches.map(b => b.value));
    if (signs.has("T") && signs.has("F")) {
      out.status = "CONFLICT";
      out.reason = "OPPOSED";
    } else if (signs.has("?")) {
      out.reason = "OPEN";
    } else {
      out.status = signs.has("T") ? "SUPPORT" : "REFUTE";
      out.reason = "UNANIMOUS";
      out.eligible = complete;
    }
    return out;
  };
})();
