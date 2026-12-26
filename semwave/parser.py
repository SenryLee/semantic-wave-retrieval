"""中国法律法规 Markdown 结构化解析器与按条/款切分器。"""

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple
import yaml

from .anchors import extract_anchors, normalize_law_name
from .phase import parse_propositions


@dataclass
class ChunkRecord:
    chunk_id: str
    doc_id: str
    doc_path: str
    law_title: str
    law_short: str
    category: str           # 法律 / 司法解释 / 行政法规
    hierarchy: str          # 编 > 章 > 节
    article_no: str         # 第X条 / 第X项
    text: str               # 含上下文前缀的完整文本
    raw_text: str           # 原始条款正文
    sentences: List[str]
    key_phrases: List[str]
    propositions: List[Dict]
    anchors: List[Tuple[str, float]]


ARTICLE_HDR_RE = re.compile(
    r"^(?:\*{0,2}|#{1,6}\s*)(第[一二三四五六七八九十百千万零〇0-9]+条(?:之[一二三四五六七八九十0-9]+)?)(?:\*{0,2})[\s\u3000：:]*"
)
ITEM_HDR_RE = re.compile(r"^(?:\*{0,2})([一二三四五六七八九十百]+、)(?:\*{0,2})\s*")
HIER_RE = re.compile(
    r"^(?:#{1,6}\s*|\*{0,2})(第[一二三四五六七八九十百]+[编分章节]\s*[^\n\*]*)(?:\*{0,2})$"
)
SENT_SPLIT_RE = re.compile(r"(?<=[。！？；])\s*|\n+")


def split_sentences(text: str) -> List[str]:
    """将条款正文切分为有意义的句子序列（用于 DCT 句轴与 Box 点云）。"""
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text) if p.strip()]
    merged: List[str] = []
    for p in parts:
        if merged and len(p) < 6:
            merged[-1] = merged[-1] + p
        else:
            merged.append(p)
    return merged if merged else [text.strip()]


def extract_key_phrases(text: str, max_phrases: int = 8) -> List[str]:
    """提取条款中的关键短语/分句（用于增强 Box 点云边界）。"""
    clauses = [c.strip("，,：:；;。！？ ") for c in re.split(r"[，,；;。！？\n]+", text)]
    candidates = [c for c in clauses if 6 <= len(c) <= 36]
    if not candidates:
        candidates = [c for c in clauses if len(c) >= 3]
    if len(candidates) <= max_phrases:
        return candidates
    step = len(candidates) / max_phrases
    return [candidates[int(i * step)] for i in range(max_phrases)]


def parse_frontmatter(content: str) -> Tuple[Dict, str]:
    """解析 YAML frontmatter 与正文。"""
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            try:
                meta = yaml.safe_load(parts[1]) or {}
                if isinstance(meta, dict):
                    return meta, parts[2].strip()
            except Exception:
                pass
    return {}, content.strip()


def _subsplit_long_article(
    raw_body: str,
    prefix: str,
    max_chars: int,
    overlap_sents: int,
) -> List[str]:
    """超长条文按段落/句子滑窗切分，保留条文上下文前缀。"""
    if len(raw_body) <= max_chars:
        return [raw_body]

    sents = split_sentences(raw_body)
    if len(sents) <= 1:
        chunks = []
        step = max(200, max_chars - 80)
        for i in range(0, len(raw_body), step):
            seg = raw_body[i : i + max_chars].strip()
            if seg:
                chunks.append(seg)
        return chunks

    sub_chunks: List[str] = []
    cur: List[str] = []
    cur_len = 0
    for s in sents:
        if cur and cur_len + len(s) > max_chars:
            sub_chunks.append("".join(cur))
            cur = cur[-overlap_sents:] if overlap_sents > 0 else []
            cur_len = sum(len(x) for x in cur)
        cur.append(s)
        cur_len += len(s)
    if cur:
        sub_chunks.append("".join(cur))
    return sub_chunks


def parse_law_file(
    file_path: str,
    root_dir: str,
    max_chunk_chars: int = 600,
    overlap_sents: int = 1,
    max_key_phrases: int = 8,
) -> Tuple[str, str, Dict, List[ChunkRecord]]:
    """
    解析单份中国法律法规 Markdown 文件，返回:
    (doc_id, doc_hash, meta, chunks)
    """
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    doc_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    rel_path = os.path.relpath(file_path, root_dir)
    doc_id = hashlib.md5(rel_path.encode("utf-8")).hexdigest()[:12]

    meta, body = parse_frontmatter(content)
    law_title = str(meta.get("标题") or os.path.splitext(os.path.basename(file_path))[0]).strip()
    law_short = normalize_law_name(law_title)
    category = str(meta.get("效力等级") or rel_path.split(os.sep)[0]).strip()

    lines = body.splitlines()
    has_articles = any(ARTICLE_HDR_RE.match(ln.strip()) for ln in lines)

    cur_book = ""
    cur_chap = ""
    cur_sec = ""

    raw_units: List[Tuple[str, str, str]] = []
    cur_art = ""
    cur_hier = ""
    buf: List[str] = []

    def flush():
        nonlocal buf
        text_joined = "\n".join(x for x in buf if x).strip()
        if text_joined and len(text_joined) >= 8:
            raw_units.append((cur_hier, cur_art, text_joined))
        buf = []

    for raw_line in lines:
        ln = raw_line.strip()
        if not ln:
            continue
        if re.match(r"^#\s+", ln) or re.match(r"^[-=]{3,}$", ln):
            continue

        hm = HIER_RE.match(ln)
        if hm and not ARTICLE_HDR_RE.match(ln):
            hdr = re.sub(r"\s+", " ", hm.group(1)).strip()
            if "编" in hdr[:8]:
                cur_book, cur_chap, cur_sec = hdr, "", ""
            elif "章" in hdr[:8]:
                cur_chap, cur_sec = hdr, ""
            elif "节" in hdr[:8]:
                cur_sec = hdr
            continue

        if has_articles:
            am = ARTICLE_HDR_RE.match(ln)
            if am:
                flush()
                cur_art = am.group(1)
                cur_hier = " > ".join(x for x in (cur_book, cur_chap, cur_sec) if x)
                rest = ln[am.end() :].strip()
                if rest:
                    buf.append(rest)
                continue
        else:
            im = ITEM_HDR_RE.match(ln)
            if im:
                flush()
                cur_art = im.group(1).rstrip("、")
                cur_hier = " > ".join(x for x in (cur_book, cur_chap, cur_sec) if x)
                rest = ln[im.end() :].strip()
                if rest:
                    buf.append(rest)
                continue

        if cur_art:
            buf.append(ln)
        else:
            if not has_articles:
                cur_art = "引言"
                buf.append(ln)

    flush()

    chunks: List[ChunkRecord] = []
    idx = 0
    for hier, art_no, raw_body in raw_units:
        prefix = f"《{law_short}》{art_no}：" if art_no else f"《{law_short}》："
        sub_bodies = _subsplit_long_article(raw_body, prefix, max_chunk_chars, overlap_sents)
        for sub_i, sub_body in enumerate(sub_bodies):
            idx += 1
            art_label = f"{art_no}({sub_i + 1}/{len(sub_bodies)})" if len(sub_bodies) > 1 else art_no
            full_text = f"《{law_short}》{art_label}：{sub_body}"
            sents = split_sentences(sub_body)
            phrases = extract_key_phrases(sub_body, max_phrases=max_key_phrases)
            props = parse_propositions(sub_body)
            ancs = extract_anchors(sub_body, law_title=law_title, article_no=art_no)
            chunk_id = f"{doc_id}_{idx:04d}"
            chunks.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    doc_id=doc_id,
                    doc_path=rel_path,
                    law_title=law_title,
                    law_short=law_short,
                    category=category,
                    hierarchy=hier,
                    article_no=art_label,
                    text=full_text,
                    raw_text=sub_body,
                    sentences=sents,
                    key_phrases=phrases,
                    propositions=props,
                    anchors=ancs,
                )
            )

    return doc_id, doc_hash, meta, chunks
