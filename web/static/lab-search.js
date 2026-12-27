// 本地词面检索。只返回原文片段和行号，所有用户文本均由调用方以纯文本展示。
(() => {
  "use strict";

  const noise = /请问|能否|能不能|有没有|是否|(?:如何|怎样|怎么)(?:计算)?|是什么|什么|哪个|哪些|多少|多久|几天|几年|分别|关于|有关|根据|情况下|情形下|规定|可以|应该|需要|[吗呢么]/gu;
  const englishNoise = new Set("a an and are at be by for from how in is it of on or the to was what when where which who with".split(" "));
  // 数值和英文按完整词匹配，避免把 20% 识别为 120% 或把 api 命中 capital。
  const article = /第[ \t　]*(?:[0-9０-９]+|[零〇一二三四五六七八九十百千]+)[ \t　]*条/u;
  const heading = new RegExp("^[#*> ]*(" + article.source + ")", "u");
  const otherTokens = /百分之[零〇一二三四五六七八九十百千]+(?:点[零〇一二三四五六七八九]+)?|[a-zA-Z][a-zA-Z0-9_]*|[-−]?[0-9０-９]+(?:[,，][0-9０-９]{3})*(?:[.．][0-9０-９]+)?(?:[ \t　]*(?:[%％℃]|°[Cc]))?/u;
  const tokens = new RegExp(article.source + "|" + otherTokens.source, "gu");
  const anchor = /^第|%$|°c$/;

  function chineseNumber(text) {
    let total = 0, part = 0;
    for (const char of text) {
      const unit = { 十: 10, 百: 100, 千: 1000 }[char];
      if (unit) {
        total += (part || 1) * unit;
        part = 0;
      } else {
        part = part * 10 + "〇一二三四五六七八九".indexOf(char === "零" ? "〇" : char);
      }
    }
    return total + part;
  }

  function key(raw) {
    if (raw.length > 512) return "";
    let text = raw.normalize("NFKC").toLowerCase().replace("−", "-").replace(/[\s,]/g, "");
    if (text.startsWith("第")) {
      const n = text.slice(1, -1);
      return "第" + (/^\d+$/.test(n) ? n : chineseNumber(n)) + "条";
    }
    if (text.startsWith("百分之")) {
      const [n, decimal = ""] = text.slice(3).split("点");
      text = chineseNumber(n) + "." + Array.from(decimal, chineseNumber).join("") + "%";
    }
    return text.replace(/(\.\d*?)0+(?=(?:%|°c)?$)/, "$1").replace(/\.(?=(?:%|°c)?$)/, "");
  }

  function keywords(query) {
    const words = new Map(), phrases = new Map();
    const rest = query.replace(tokens, raw => {
      const word = key(raw);
      if (!englishNoise.has(word)) words.set(word, anchor.test(word) ? 5 : 2);
      return " ";
    });
    // 只切分查询。短语优先，重叠双字词能跨越问句与法规的不同分词边界。
    for (const phrase of rest.replace(noise, " ").match(/\p{Script=Han}+/gu) || []) {
      if (/^[的是了和与在有]+$/.test(phrase) || (phrase.length < 2 && phrase !== query)) continue;
      if (phrase.length <= 32) phrases.set(phrase, Math.min(5, phrase.length));
      for (let i = 1; i < phrase.length; i++) {
        const pair = phrase.slice(i - 1, i + 1);
        if (!/[的是了和与在]/.test(pair) && !phrases.has(pair)) phrases.set(pair, 1);
      }
    }
    return { words, phrases: [...phrases].slice(0, 64) };
  }

  function* passages(text, words, phrases) {
    const lines = text.split(/\r\n?|\n/);
    let section = "";
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) continue;
      // 标题后的续段沿用条号，遇到下一条、章或节时切换。引用其他条款不改变归属。
      const header = line.match(heading);
      if (header) section = key(header[1]);
      else if (/^(?:#|[* ]*第\S{1,12}[章编节])/.test(line)) section = "";
      // 按整行识别数字和英文，防止窗口将 120% 截断成 20%。
      const iterator = words.size ? line.matchAll(tokens) : null;
      let next = iterator?.next().value;
      let active = [];
      // 长行使用重叠窗口，以便命中横跨边界的短语。行号始终指向原文。
      for (let start = 0; start < line.length; start += 320) {
        const end = start + 360;
        if (start) active = active.filter(token => token.index >= start);
        while (next && next.index < end) {
          const word = key(next[0]);
          if (words.has(word)) active.push({ word, term: next[0], index: next.index });
          next = iterator.next().value;
        }
        const part = line.slice(start, end);
        const matches = new Map();
        for (const { word, term, index } of active) {
          if (index + term.length <= end) matches.set(word, term);
        }
        for (const [word] of phrases) {
          if (part.includes(word)) matches.set(word, word);
        }
        yield { text: part, line: i + 1, matches, section };
        if (end >= line.length) break;
      }
    }
  }

  globalThis.searchPassages = function searchPassages(docs, query, limit = 15) {
    const q = query.trim().slice(0, 512).toLowerCase();
    if (!q || !(limit > 0)) return [];
    const { words, phrases } = keywords(q);
    if (!words.size && !phrases.length) return [];
    // 第一遍只统计查询词的段落频率，第二遍保留 Top K，避免高频词产生大量结果对象。
    const frequencies = new Map(), hits = [];
    let count = 0;
    for (const doc of docs) {
      for (const { matches } of passages(doc.text, words, phrases)) {
        count++;
        for (const word of matches.keys()) {
          frequencies.set(word, (frequencies.get(word) || 0) + 1);
        }
      }
    }
    const weights = new Map([...words, ...phrases]);
    for (const [word, df] of frequencies) {
      weights.set(word, weights.get(word) * (1 + Math.log((count + 1) / (df + 1))));
    }
    const ratioQuestion = /比例|百分|占比/.test(q);
    const anchors = [...words.keys()].filter(word => anchor.test(word));
    for (const { id, name, text: body } of docs) {
      const titleMatch = phrases.some(([word]) => word.length >= 2 && name.includes(word));
      for (const { text, line, matches, section } of passages(body, words, phrases)) {
        if (!matches.size) continue;
        const inArticle = words.has(section) && !matches.has(section);
        if (!inArticle && anchors.length && !anchors.some(word => matches.has(word))) continue;
        let score = inArticle ? (weights.get(section) || 0) : 0;
        for (const word of matches.keys()) score += weights.get(word);
        if (text.toLowerCase().includes(q)) score *= 2;
        if (ratioQuestion && /百分之|[%％]/.test(text)) score *= 2.5;
        if (titleMatch) score *= 1.25;
        score /= 1 + text.length / 800;
        if (hits.length === limit && score <= hits[limit - 1].score) continue;
        const duplicate = hits.findIndex(hit => hit.id === id && hit.line === line);
        if (duplicate >= 0) {
          if (hits[duplicate].score >= score) continue;
          hits.splice(duplicate, 1);
        }
        hits.push({ id, text, line, matches, score });
        hits.sort((a, b) => b.score - a.score);
        if (hits.length > limit) hits.pop();
      }
    }
    return hits.map(({ id, text, line, matches }) => {
      const terms = [...matches.values()].sort((a, b) => b.length - a.length);
      return { id, text, line, terms: terms.filter((t, i) => !terms.slice(0, i).some(s => s.includes(t))) };
    });
  };
})();
