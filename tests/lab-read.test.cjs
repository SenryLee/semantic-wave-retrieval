"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
require("../web/static/lab-read.js");

const read = (name, ...parts) => globalThis.readMaterial(Object.assign(new Blob(parts), { name }));

test("保留原文和 JSON 数字，中文文本可回退至 GB18030", async () => {
  const raw = '{"n":9007199254740993, "n":200000.01}\n';
  assert.equal(await read("金额.JSON", raw), raw);
  assert.equal(await read("说明.md", "两行\r\n中文"), "两行\r\n中文");
  const gb = Uint8Array.of(0xd6, 0xd0, 0xce, 0xc4);
  assert.equal(await read("资料.txt", gb), "中文");
  await assert.rejects(read("请求.json", gb), /UTF-8/);
});

test("拒绝过大、空白、错误类型与损坏的文件", async () => {
  const MiB = 1024 * 1024;
  await assert.rejects(read("大.json", new Uint8Array(MiB + 1)), /1 MiB/);
  await assert.rejects(read("大.pdf", new Uint8Array(10 * MiB + 1)), /10 MiB/);
  await assert.rejects(read("空白.txt", "  \n"), /未提取到文字/);
  await assert.rejects(read("旧格式.doc", "文档"), /DOCX/);
  await assert.rejects(read("损坏.docx", "abc"), /DOCX/);
});
