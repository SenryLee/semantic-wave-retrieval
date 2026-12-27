// 在仓库根目录运行 node --test tests/lab-search.test.cjs
"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
require("../web/static/lab-search.js");

function doc(text, name = "笔记.txt") {
  return { text, id: name, name };
}

test("中文法规问句定位到原文行号，保留原文的中文条号和比例", () => {
  const laws = ["中华人民共和国民法典.md", "中华人民共和国企业破产法.md"].map(name =>
    doc(readFileSync(join(__dirname, "../sample-laws/法律", name), "utf8"), name)
  );
  for (const [query, law, excerpt] of [
    ["民法典中定金数额最高不得超过主合同标的额的百分之多少", 0, "不得超过主合同标的额的百分之二十"],
    ["第586条", 0, "第五百八十六条"],
    ["企业破产法中债权人申报债权的期限最短和最长分别是多久", 1, "最短不得少于三十日"],
  ]) {
    const [hit] = searchPassages(laws, query);
    assert.equal(hit.id, laws[law].id);
    assert.ok(hit.text.includes(excerpt));
    assert.equal(hit.text, laws[law].text.split(/\r?\n/)[hit.line - 1].trim());
    assert.ok(hit.terms.length > 0 && hit.terms.every(term => hit.text.includes(term)));
  }
});

test("空查询、疑问词和仅文件名命中不会产生证据", () => {
  const files = [doc("这是什么？the answer is yes.", "温度要求.txt")];
  for (const query of ["", "  ", "？？", "请问是什么", "what is the", "温度", "不存在"]) {
    assert.deepEqual(searchPassages(files, query), []);
  }
});

test("英文整词不区分大小写，返回未经 HTML 拼接的原文", () => {
  const phrases = doc("rapid response\r\n\r\nAPI version\rAPI Status <draft>");
  assert.deepEqual(searchPassages([phrases], "api status", 1), [
    { id: phrases.id, line: 4, text: "API Status <draft>", terms: ["Status", "API"] },
  ]);
  assert.equal(searchPassages([phrases], "api").length, 2);
});

test("比例、条号与小数严格匹配，不误命中更长数字", () => {
  const numbers = doc("2%\n120%\n２０.０％\n百分之二十\n百分之二十点五\n第586条\n200000.01元\n200000.02元");
  const lines = query => searchPassages([numbers], query).map(hit => hit.line).sort();
  assert.deepEqual(lines("20%"), [3, 4]);
  assert.deepEqual(lines("20.5%"), [5]);
  assert.deepEqual(lines("第五百八十六条"), [6]);
  assert.deepEqual(lines("200000.01"), [7]);
});

test("跨窗口保留完整短语，同一行仅返回一次，限制结果条数", () => {
  const text = "甲".repeat(358) + "紧急出口" + "乙".repeat(500);
  const files = [doc(text), doc("紧急出口\n".repeat(20), "其他.txt")];
  const [hit] = searchPassages([files[0]], "紧急出口");
  assert.ok(text.includes(hit.text) && hit.text.includes("紧急出口"));
  assert.equal(hit.line, 1);
  assert.equal(searchPassages(files, "紧急出口").length, 15);
  assert.deepEqual(searchPassages(files, "紧急出口", 0), []);
});

test("窗口截断不能制造百分比和英文命中，温度保留符号和单位", () => {
  const prefix = "甲".repeat(319);
  const files = [doc(prefix + "120%\n" + prefix + "rapid\n26日\n26℃\n−26.0℃")];
  assert.deepEqual(searchPassages(files, "20%"), []);
  assert.deepEqual(searchPassages(files, "apid"), []);
  assert.deepEqual(searchPassages(files, "26℃").map(hit => hit.line), [4]);
  assert.deepEqual(searchPassages(files, "-26°C").map(hit => hit.line), [5]);
});

test("PDF 文本的空格与金额千分位不改变检索值", () => {
  const source = doc("第 五百八十六 条\n20 %\n26 ℃\n200,000.01 元");
  for (const [q,expected] of [["第586条",1], ["20%",2], ["26℃",3], ["200000.01元",4]]) {
    assert.deepEqual(searchPassages([source], q).map(hit => hit.line), [expected]);
  }
  assert.deepEqual(searchPassages([source], "0.01"), []);
});

test("条号和内容同时查询时，返回本条的正文续段", () => {
  const source = doc("**第五百八十六条** 定金担保\n\n定金不得超过主合同标的额的百分之二十。\n第五百八十七条 定金罚则\n定金比例为百分之十。");
  const hits = searchPassages([source], "民法典第586条定金比例是多少");
  assert.equal(hits[0].line, 3);
  assert.deepEqual(hits.map(x => x.line).sort(), [1,3]);
});
