// 从仓库根目录运行 node --test tests/lab-offline.test.cjs
"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
require("../web/static/lab-offline.js");

const read = name => readFileSync(join(__dirname, name), "utf8");
const room = () => JSON.parse(read("../examples/claims/room.json"));
const verify = request => globalThis.verifyOffline(JSON.stringify(request));

test("核验 27 组 v3.1 完整快照，输入顺序不影响输出", () => {
  const rows = read("fixtures/claims.jsonl").trim().split("\n").map(JSON.parse);
  assert.equal(rows.length, 27);
  for (const { case: name, request, result } of rows) {
    assert.deepEqual(verify(request), result, name);
    request.facts.reverse();
    request.rules.reverse();
    assert.deepEqual(verify(request), result, name);
  }
});

test("大整数解析及乘法不丢精度", () => {
  const raw = read("../examples/claims/amount.json")
    .replaceAll("20000001", "9007199254740993")
    .replaceAll("100000000", "45035996273704964");
  // 5 × 9007199254740993 = 45035996273704965
  assert.equal(verifyOffline(raw).status, "SUPPORT");
  assert.equal(verifyOffline(raw.replaceAll("45035996273704964", "45035996273704965")).status,
    "REFUTE");
});

test("JSON 保留键名与整数词法，拒绝重复、截断、小数和非法 Unicode", () => {
  const raw = JSON.stringify(room());
  const replace = newText => raw.replace('"asof":14', newText);
  assert.throws(() => verifyOffline(replace('"asof":14,"\\u0061sof":14')), /重复键/);
  for (const n of ["1.0", "14e0", "-1E+1", "01", "+1", "NaN", "Infinity", "true", '"14"']) {
    assert.throws(() => verifyOffline(replace('"asof":' + n)), Error, n);
  }
  for (const bad of [null, "", "null", "{", "[]", raw + "{}", raw.slice(0, -1), raw.slice(0, -1) + ",}",
    raw.replace("甲室", "\\ud800"), raw.replace("甲室", "\\q"), raw.replace("甲室", "\n")]) {
    assert.throws(() => verifyOffline(bad), /JSON|请求|Unicode/);
  }
});

test("校验不可见记录、规则树、域、来源及时间区间", () => {
  for (const change of [
    d => d.spec = 3.1,
    d => d.query.complete = 1,
    d => d.query.actor = "甲室 值班员",
    d => d.query.hidden = true,
    d => d.fields.x.domain = [260, 260],
    d => d.fields.m.domain = [0],
    d => d.facts[1].values.x.value = 123,
    d => d.facts[1].values.x.unit = "fen",
    d => d.facts[1].id = "R1",
    d => d.rules[0].known = [7, 7],
    d => d.rules[0].source.start = 40,
    d => d.rules[0].expr = { any: [] },
    d => d.rules[0].expr = { not: null },
    d => d.rules[0].expr.all[2].terms.x = 0,
    d => d.rules[0].expr.all[2].op = "toString",
    d => d.rules[0].expr.all[2].terms = { constructor: 1 },
  ]) {
    const data = room();
    change(data);
    assert.throws(() => verify(data), Error, String(change));
  }
});

test("合法特殊键不访问原型，Unicode 采用码点排序", () => {
  const raw = JSON.stringify(room()).replaceAll('"x"', '"__proto__"')
    .replaceAll('"m"', '"constructor"').replace('"T0"', '"🔍"').replace('"M"', '"\ue000"');
  const report = verifyOffline(raw);
  assert.deepEqual(report.positive, [["R2", "\ue000", "🔍"]]);
  assert.deepEqual(report.active, ["\ue000", "🔍"]);
  assert.throws(() => verifyOffline(raw.replace('{"spec"', '{"__proto__":{},"spec"')), /字段/);
});

test("同一个未知变量共享取值，恒真和恒假只需规则证据", () => {
  const data = room();
  data.facts = [];
  const rule = data.rules[1];
  const atom = rule.expr.all[2];
  for (const [op, side] of [["all", "negative"], ["any", "positive"]]) {
    rule.expr = { [op]: [atom, { not: atom }] };
    assert.deepEqual(verify(data)[side], [["R2"]]);
  }
});

test("离线规模超限时抛出错误，不给出截断后的结论", () => {
  assert.throws(() => verifyOffline("中".repeat(350000)), /1 MiB/);
  assert.throws(() => verifyOffline("[".repeat(45) + "]".repeat(45)), /嵌套/);
  assert.throws(() => verifyOffline("9".repeat(129)), /128/);
  const many = room();
  many.facts = Array.from({ length: 11 }, (_, i) => ({ ...many.facts[0], id: String(i) }));
  assert.throws(() => verify(many), /10 条/);
  many.facts.pop();
  many.fields.x.domain = Array.from({ length: 200 }, (_, i) => i);
  assert.throws(() => verify(many), /规模超限/);
});
