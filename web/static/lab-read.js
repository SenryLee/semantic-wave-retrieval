/* 本地读取，不上传文件。DOCX 只解释主文档文字，PDF.js 只请求文本层。 */
(() => {
  "use strict";
  const MiB = 1024 * 1024;
  const utf8 = new TextDecoder("utf-8", { fatal: true });
  const fail = message => { throw new Error(message); };

  function decode(bytes, json) {
    try {
      return utf8.decode(bytes);
    } catch {
      if (json) fail("JSON 文件必须使用 UTF-8 编码。");
      try {
        return new TextDecoder("gb18030", { fatal: true }).decode(bytes);
      } catch {
        fail("无法识别文本编码，请另存为 UTF-8 后重试。");
      }
    }
  }

  // 只接受一个 word/document.xml。根据中央目录读取长度，兼容带数据描述符的 ZIP。
  async function documentXml(bytes) {
    const view = new DataView(bytes.buffer);
    const u16 = offset => view.getUint16(offset, true);
    const u32 = offset => view.getUint32(offset, true);
    const target = new TextEncoder().encode("word/document.xml");
    const matches = (start, length) =>
      length === target.length && target.every((byte, i) => bytes[start + i] === byte);
    const bad = () => fail("DOCX 结构损坏或不受支持，请另存为未加密的 DOCX。");
    let end = bytes.length - 22;
    const min = Math.max(0, end - 65535);
    while (end >= min && (u32(end) !== 0x06054b50 || end + 22 + u16(end + 20) !== bytes.length)) end--;
    if (end < min || u16(end + 4) || u16(end + 6)) bad();
    let pos = u32(end + 16);
    const directory = pos;
    if (directory + u32(end + 12) !== end) bad();
    let entry;
    for (let n = u16(end + 10); n > 0; n--) {
      if (pos + 46 > end || u32(pos) !== 0x02014b50) bad();
      const nameSize = u16(pos + 28);
      if (matches(pos + 46, nameSize)) {
        if (entry || (u16(pos + 8) & 1)) bad();
        entry = { offset: u32(pos + 42), method: u16(pos + 10), packed: u32(pos + 20), size: u32(pos + 24) };
      }
      pos += 46 + nameSize + u16(pos + 30) + u16(pos + 32);
    }
    if (!entry || pos !== end) bad();
    const { offset, method, packed, size } = entry;
    if (size > 16 * MiB) fail("DOCX 正文解压后超过 16 MiB，请分段导入。");
    if (offset + 30 > directory || u32(offset) !== 0x04034b50 || u16(offset + 8) !== method) bad();
    if ((u16(offset + 6) & 1) || !matches(offset + 30, u16(offset + 26))) bad();
    const start = offset + 30 + u16(offset + 26) + u16(offset + 28);
    if (start + packed > directory || ![0, 8].includes(method)) bad();
    const body = bytes.subarray(start, start + packed);
    if (!method) {
      if (body.length !== size) bad();
      return utf8.decode(body);
    }
    if (!globalThis.DecompressionStream) fail("此浏览器不支持 DOCX 解压，请升级浏览器或另存为 TXT。");
    const stream = new Blob([body]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    const reader = stream.getReader();
    const output = new Uint8Array(size);
    let used = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (used + value.length > size) {
        await reader.cancel();
        bad();
      }
      output.set(value, used);
      used += value.length;
    }
    if (used !== size) bad();
    return utf8.decode(output);
  }

  async function docxText(bytes) {
    const xml = await documentXml(bytes);
    if (/<!DOCTYPE|<!ENTITY/i.test(xml)) fail("无法读取含外部声明的 DOCX。");
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    const ns = doc.documentElement.namespaceURI;
    const body = doc.getElementsByTagNameNS(ns, "body")[0];
    if (!body || doc.querySelector("parsererror") || ![
      "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "http://purl.oclc.org/ooxml/wordprocessingml/main"
    ].includes(ns)) fail("DOCX 正文格式不正确。");
    const chunks = [];
    const walker = doc.createTreeWalker(body, NodeFilter.SHOW_ELEMENT, node =>
      node.namespaceURI === ns && ["del", "moveFrom"].includes(node.localName)
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);
    for (let node; (node = walker.nextNode());) {
      if (node.namespaceURI !== ns) continue;
      switch (node.localName) {
        case "t":
          if (node.childElementCount) fail("DOCX 文字节点格式不正确。");
          chunks.push(node.textContent);
          break;
        case "tab": chunks.push("\t"); break;
        case "p": case "br": case "cr": chunks.push("\n"); break;
      }
    }
    return chunks.join("").trim();
  }

  const assets = "/static/lab-libs/";
  let maps;
  class LocalMaps {
    async fetch({ kind, filename }) {
      if (kind !== "cMapUrl") fail("不支持此 PDF 字体资源。");
      maps ??= globalThis.SEMWAVE_PDFJS?.cmaps || fetch(assets + "cmaps.json").then(r => r.json());
      const encoded = (await maps)[filename];
      if (typeof encoded !== "string") fail("缺少 PDF 字符映射。");
      return Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    }
  }

  async function pdfText(bytes) {
    const embedded = globalThis.SEMWAVE_PDFJS;
    let pdf;
    try {
      pdf = await import(embedded?.module || assets + "pdf.min.mjs");
      pdf.GlobalWorkerOptions.workerSrc = embedded?.worker || assets + "pdf.worker.min.mjs";
    } catch {
      fail("PDF 组件不可用，请使用新版浏览器或在服务端运行 python web/build_lab_libs.py。");
    }
    const task = pdf.getDocument({
      data: bytes, BinaryDataFactory: LocalMaps, useWorkerFetch: false, useWasm: false,
      disableFontFace: true, useSystemFonts: true, disableWorkerRendering: true,
    });
    try {
      const document = await task.promise;
      if (document.numPages > 200) fail("PDF 超过 200 页，请分段导入。");
      const pages = [];
      let length = 0;
      for (let i = 1; i <= document.numPages; i++) {
        const page = await document.getPage(i);
        const { items } = await page.getTextContent();
        // 部分公式字体将未映射的字形输出为 NUL。保留边界，不误判整份 PDF 为二进制文本。
        const text = items.map(item => item.str.replaceAll("\0", " ") + (item.hasEOL ? "\n" : "")).join("");
        length += text.length;
        if (length > 2 * MiB) fail("PDF 正文过长，请分段导入。");
        pages.push(text);
        page.cleanup();
      }
      return pages.join("\n").trim();
    } catch (error) {
      if (error.name === "PasswordException") fail("PDF 有密码保护，请导入已解密的副本。");
      if (error.name === "InvalidPDFException") fail("PDF 格式不正确，请检查文件。");
      throw error;
    } finally {
      await task.destroy();
    }
  }

  globalThis.readMaterial = async file => {
    const ext = file.name.split(".").pop().toLowerCase();
    if (!["txt", "md", "json", "docx", "pdf"].includes(ext)) fail("请导入 TXT、MD、JSON、DOCX 或 PDF 文件。");
    const limit = ext === "json" ? 1 : 10;
    if (file.size > limit * MiB) fail("文件不能超过 " + limit + " MiB，请分段导入。");
    const bytes = new Uint8Array(await file.arrayBuffer());
    let text;
    if (ext === "docx") {
      try {
        text = await docxText(bytes);
      } catch (error) {
        if (error instanceof TypeError) fail("DOCX 无法解压，请检查文件或升级浏览器。");
        throw error;
      }
    } else if (ext === "pdf") {
      text = await pdfText(bytes);
    } else {
      text = decode(bytes, ext === "json");
    }
    if (text.includes("\0")) fail("无法识别文本，请另存为 UTF-8 编码。");
    if (!text.trim()) fail("未提取到文字。扫描件或图片请先做 OCR 文字识别。");
    return text;
  };
})();
