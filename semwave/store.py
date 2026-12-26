"""SQLite (FTS5 + 锚点倒排 + 元数据) 与 NumPy 向量索引持久化管理。"""

import glob
import json
import os
import sqlite3
import time
from typing import Dict, List, Tuple
import jieba
import numpy as np

from .config import WaveConfig
from .encoder import WaveEncoder, compute_box_bounds, compute_dct_harmonics, _l2_normalize
from .parser import ChunkRecord, parse_law_file
from .phase import parse_propositions


def tokenize_for_fts(text: str) -> str:
    """用 jieba 切词生成空格分隔文本供 SQLite FTS5 BM25 索引。"""
    toks = [t.strip() for t in jieba.cut(text) if t.strip()]
    return " ".join(toks)


class WaveIndexStore:
    def __init__(self, index_dir: str):
        self.index_dir = index_dir
        os.makedirs(index_dir, exist_ok=True)
        self.db_path = os.path.join(index_dir, "index.db")
        self.vec_path = os.path.join(index_dir, "vectors.npz")
        self.sent_vecs_path = os.path.join(index_dir, "sent_vecs.npy")
        self.sent_offsets_path = os.path.join(index_dir, "sent_offsets.npy")
        self.meta_path = os.path.join(index_dir, "build_meta.json")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                doc_path TEXT UNIQUE,
                doc_hash TEXT,
                law_title TEXT,
                category TEXT,
                chunk_count INTEGER,
                updated_at REAL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                row_idx INTEGER PRIMARY KEY,
                chunk_id TEXT UNIQUE,
                doc_id TEXT,
                doc_path TEXT,
                law_title TEXT,
                law_short TEXT,
                category TEXT,
                hierarchy TEXT,
                article_no TEXT,
                text TEXT,
                raw_text TEXT,
                sentences_json TEXT,
                phase_json TEXT,
                anchors_json TEXT
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                tokens,
                tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS anchor_index (
                anchor_key TEXT,
                row_idx INTEGER,
                weight REAL
            );
            CREATE INDEX IF NOT EXISTS idx_anchor_key ON anchor_index(anchor_key);
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            """
        )

    def refresh_phases(self) -> Dict:
        """仅按最新命题相位规则刷新 SQLite 中全部条文的 phase_json（秒级完成，无需重算向量）。"""
        t0 = time.time()
        conn = self._connect()
        rows = conn.execute("SELECT row_idx, raw_text FROM chunks ORDER BY row_idx").fetchall()
        updates = []
        for r in rows:
            props = parse_propositions(r["raw_text"], is_query=False)
            updates.append((json.dumps(props, ensure_ascii=False), r["row_idx"]))
        conn.executemany("UPDATE chunks SET phase_json = ? WHERE row_idx = ?", updates)
        conn.commit()
        conn.close()
        return {"refreshed_chunks": len(updates), "elapsed_sec": round(time.time() - t0, 2)}

    def _update_build_meta(self, conn: sqlite3.Connection, extra: Dict | None = None) -> Dict:
        cat_files: Dict[str, int] = {}
        cat_chunks: Dict[str, int] = {}
        num_files = 0
        num_chunks = 0
        for row in conn.execute("SELECT category, chunk_count FROM documents"):
            c = row["category"] or "未分类"
            cat_files[c] = cat_files.get(c, 0) + 1
            cat_chunks[c] = cat_chunks.get(c, 0) + int(row["chunk_count"])
            num_files += 1
            num_chunks += int(row["chunk_count"])

        index_bytes = sum(
            os.path.getsize(p)
            for p in (self.db_path, self.vec_path, self.sent_vecs_path, self.sent_offsets_path)
            if os.path.exists(p)
        )
        prev = {}
        if os.path.exists(self.meta_path):
            try:
                prev = json.load(open(self.meta_path, "r", encoding="utf-8"))
            except Exception:
                prev = {}
        summary = {
            **prev,
            "num_files": num_files,
            "num_chunks": num_chunks,
            "category_files": cat_files,
            "category_chunks": cat_chunks,
            "index_size_bytes": index_bytes,
            "index_size_mb": round(index_bytes / (1024 * 1024), 2),
        }
        if extra:
            summary.update(extra)
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        return summary

    def ingest_files(
        self,
        file_paths: List[str],
        root_dir: str,
        config: WaveConfig,
        encoder: WaveEncoder,
    ) -> Dict:
        """
        增量追加新上传的 .md/.txt 法规文档到现有波弦索引（不破坏原语料，秒级入库）。
        """
        t0 = time.time()
        conn = self._connect()
        self.init_schema(conn)

        existing_hashes: Dict[str, str] = {}
        for row in conn.execute("SELECT doc_path, doc_hash FROM documents"):
            existing_hashes[row["doc_path"]] = row["doc_hash"]

        new_docs = []
        skipped_files = 0
        for fp in file_paths:
            doc_id, doc_hash, meta, chunks = parse_law_file(
                fp,
                root_dir,
                max_chunk_chars=config.max_chunk_chars,
                overlap_sents=config.chunk_overlap_sents,
                max_key_phrases=config.max_key_phrases,
            )
            rel_path = os.path.join("uploads", os.path.relpath(fp, root_dir))
            if existing_hashes.get(rel_path) == doc_hash:
                skipped_files += 1
                continue
            # 防止 chunk_id 与既有记录冲突，重写 doc_path 为 uploads/...
            for ch in chunks:
                ch.doc_path = rel_path
                if not ch.category or ch.category == ".":
                    ch.category = "自定义导入"
            new_docs.append((doc_id, rel_path, doc_hash, meta, chunks))

        if not new_docs:
            conn.close()
            return {
                "added_files": 0,
                "skipped_files": skipped_files,
                "added_chunks": 0,
                "elapsed_sec": round(time.time() - t0, 2),
            }

        new_chunks: List[ChunkRecord] = []
        for _, _, _, _, chs in new_docs:
            new_chunks.extend(chs)

        # 加载已有向量矩阵
        old_vecs = np.load(self.vec_path)
        old_v_doc = old_vecs["v_doc"]
        old_c_low = old_vecs["c_low"]
        old_c_high = old_vecs["c_high"]
        old_has_high = old_vecs["has_high"]
        old_box_min = old_vecs["box_min"]
        old_box_max = old_vecs["box_max"]
        global_std = old_vecs["global_std"].astype(np.float32)

        old_sent_vecs = np.load(self.sent_vecs_path)
        old_sent_offsets = np.load(self.sent_offsets_path)
        base_row_idx = int(old_v_doc.shape[0])
        base_sent_offset = int(old_sent_offsets[-1])

        all_sents: List[str] = []
        sent_slices: List[Tuple[int, int]] = []
        all_phrases: List[str] = []
        phrase_slices: List[Tuple[int, int]] = []
        chunk_full_texts: List[str] = []

        for ch in new_chunks:
            chunk_full_texts.append(ch.text)
            s_start = len(all_sents)
            for si, s in enumerate(ch.sentences):
                all_sents.append(f"《{ch.law_short}》{s}" if si == 0 else s)
            sent_slices.append((s_start, len(all_sents)))
            p_start = len(all_phrases)
            all_phrases.extend(ch.key_phrases)
            phrase_slices.append((p_start, len(all_phrases)))

        chunk_vecs = encoder.encode_texts(chunk_full_texts, is_query=False, batch_size=128)
        sent_vecs_new = encoder.encode_texts(all_sents, is_query=False, batch_size=256)
        phrase_vecs_new = encoder.encode_texts(all_phrases, is_query=False, batch_size=256) if all_phrases else np.zeros((0, chunk_vecs.shape[1]), dtype=np.float32)

        d = chunk_vecs.shape[1]
        margin = config.box_margin_ratio * global_std
        n_new = len(new_chunks)
        low_dim = config.dct_low_order * d
        high_dim = (config.dct_high_end - config.dct_low_order) * d

        v_doc_new = np.empty((n_new, d), dtype=np.float32)
        c_low_new = np.empty((n_new, low_dim), dtype=np.float16)
        c_high_new = np.empty((n_new, high_dim), dtype=np.float16)
        has_high_new = np.zeros(n_new, dtype=bool)
        box_min_new = np.empty((n_new, d), dtype=np.float16)
        box_max_new = np.empty((n_new, d), dtype=np.float16)
        sent_offsets_new = np.zeros(n_new, dtype=np.int32)

        for idx, ch in enumerate(new_chunks):
            s0, s1 = sent_slices[idx]
            p0, p1 = phrase_slices[idx]
            s_vecs = sent_vecs_new[s0:s1]
            p_vecs = phrase_vecs_new[p0:p1]
            sent_offsets_new[idx] = base_sent_offset + s1

            mean_sv = _l2_normalize(s_vecs.mean(axis=0))
            v_doc_new[idx] = _l2_normalize(0.65 * chunk_vecs[idx] + 0.35 * mean_sv)

            cl, ch_vec, hh = compute_dct_harmonics(
                s_vecs,
                target_len=config.dct_resample_len,
                low_order=config.dct_low_order,
                high_end=config.dct_high_end,
            )
            c_low_new[idx] = cl.astype(np.float16)
            c_high_new[idx] = ch_vec.astype(np.float16)
            has_high_new[idx] = hh

            cloud_parts = [s_vecs, chunk_vecs[idx : idx + 1]]
            if p1 > p0:
                cloud_parts.append(p_vecs)
            cloud = np.vstack(cloud_parts)
            b_lo, b_hi = compute_box_bounds(cloud, quantile=config.box_quantile, margin=margin)
            box_min_new[idx] = b_lo.astype(np.float16)
            box_max_new[idx] = b_hi.astype(np.float16)

        now_ts = time.time()
        doc_rows = []
        for doc_id, rel_path, doc_hash, meta, chunks in new_docs:
            law_title = str(meta.get("标题") or os.path.splitext(os.path.basename(rel_path))[0])
            cat = str(meta.get("效力等级") or "自定义导入")
            doc_rows.append((doc_id, rel_path, doc_hash, law_title, cat, len(chunks), now_ts))
        conn.executemany(
            "INSERT OR REPLACE INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
            doc_rows,
        )

        chunk_rows = []
        fts_rows = []
        anc_rows = []
        for offset, ch in enumerate(new_chunks):
            ridx = base_row_idx + offset
            chunk_rows.append(
                (
                    ridx,
                    ch.chunk_id,
                    ch.doc_id,
                    ch.doc_path,
                    ch.law_title,
                    ch.law_short,
                    ch.category,
                    ch.hierarchy,
                    ch.article_no,
                    ch.text,
                    ch.raw_text,
                    json.dumps(ch.sentences, ensure_ascii=False),
                    json.dumps(ch.propositions, ensure_ascii=False),
                    json.dumps(ch.anchors, ensure_ascii=False),
                )
            )
            fts_rows.append((ch.chunk_id, tokenize_for_fts(ch.text)))
            for ak, aw in ch.anchors:
                anc_rows.append((ak, ridx, float(aw)))

        conn.executemany(
            "INSERT OR REPLACE INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            chunk_rows,
        )
        conn.executemany("INSERT INTO chunks_fts(chunk_id, tokens) VALUES (?, ?)", fts_rows)
        conn.executemany("INSERT INTO anchor_index VALUES (?, ?, ?)", anc_rows)
        conn.commit()

        np.savez_compressed(
            self.vec_path,
            v_doc=np.vstack([old_v_doc, v_doc_new]),
            c_low=np.vstack([old_c_low, c_low_new]),
            c_high=np.vstack([old_c_high, c_high_new]),
            has_high=np.concatenate([old_has_high, has_high_new]),
            box_min=np.vstack([old_box_min, box_min_new]),
            box_max=np.vstack([old_box_max, box_max_new]),
            global_std=global_std,
        )
        np.save(self.sent_vecs_path, np.vstack([old_sent_vecs, sent_vecs_new.astype(np.float16)]))
        np.save(self.sent_offsets_path, np.concatenate([old_sent_offsets, sent_offsets_new]))

        summary = self._update_build_meta(conn)
        conn.close()
        return {
            "added_files": len(new_docs),
            "skipped_files": skipped_files,
            "added_chunks": len(new_chunks),
            "elapsed_sec": round(time.time() - t0, 2),
            "total_files": summary["num_files"],
            "total_chunks": summary["num_chunks"],
        }

    def build_from_directory(
        self,
        corpus_dir: str,
        config: WaveConfig,
        encoder: WaveEncoder,
        force_rebuild: bool = False,
    ) -> Dict:
        """
        扫描语料目录（支持 .md 与 .txt）并完成增量检测与波弦全量编码建库。
        """
        t0 = time.time()
        md_files = sorted(
            glob.glob(os.path.join(corpus_dir, "**", "*.md"), recursive=True)
            + glob.glob(os.path.join(corpus_dir, "**", "*.txt"), recursive=True)
        )
        if not md_files:
            raise ValueError(f"未在 {corpus_dir} 下找到任何 .md/.txt 文件")

        conn = self._connect()
        self.init_schema(conn)

        existing_hashes: Dict[str, str] = {}
        if not force_rebuild:
            for row in conn.execute("SELECT doc_path, doc_hash FROM documents"):
                existing_hashes[row["doc_path"]] = row["doc_hash"]

        parsed_docs = []
        changed = False
        for fp in md_files:
            doc_id, doc_hash, meta, chunks = parse_law_file(
                fp,
                corpus_dir,
                max_chunk_chars=config.max_chunk_chars,
                overlap_sents=config.chunk_overlap_sents,
                max_key_phrases=config.max_key_phrases,
            )
            rel_path = os.path.relpath(fp, corpus_dir)
            if existing_hashes.get(rel_path) != doc_hash:
                changed = True
            parsed_docs.append((doc_id, rel_path, doc_hash, meta, chunks))

        if (
            not force_rebuild
            and not changed
            and len(existing_hashes) == len(parsed_docs)
            and os.path.exists(self.vec_path)
            and os.path.exists(self.meta_path)
        ):
            conn.close()
            with open(self.meta_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            cached["incremental_skipped"] = True
            return cached

        all_chunks: List[ChunkRecord] = []
        for _, _, _, _, chunks in parsed_docs:
            all_chunks.extend(chunks)

        num_chunks = len(all_chunks)
        t_parse = time.time() - t0

        all_sents: List[str] = []
        sent_slices: List[Tuple[int, int]] = []
        all_phrases: List[str] = []
        phrase_slices: List[Tuple[int, int]] = []
        chunk_full_texts: List[str] = []

        for ch in all_chunks:
            chunk_full_texts.append(ch.text)
            s_start = len(all_sents)
            for si, s in enumerate(ch.sentences):
                all_sents.append(f"《{ch.law_short}》{s}" if si == 0 else s)
            sent_slices.append((s_start, len(all_sents)))

            p_start = len(all_phrases)
            all_phrases.extend(ch.key_phrases)
            phrase_slices.append((p_start, len(all_phrases)))

        t_enc0 = time.time()
        chunk_vecs = encoder.encode_texts(chunk_full_texts, is_query=False, batch_size=128)
        sent_vecs_all = encoder.encode_texts(all_sents, is_query=False, batch_size=256)
        phrase_vecs_all = encoder.encode_texts(all_phrases, is_query=False, batch_size=256)
        t_enc = time.time() - t_enc0

        d = chunk_vecs.shape[1]
        global_std = sent_vecs_all.std(axis=0).astype(np.float32)
        margin = config.box_margin_ratio * global_std

        low_dim = config.dct_low_order * d
        high_dim = (config.dct_high_end - config.dct_low_order) * d

        v_doc = np.empty((num_chunks, d), dtype=np.float32)
        c_low = np.empty((num_chunks, low_dim), dtype=np.float16)
        c_high = np.empty((num_chunks, high_dim), dtype=np.float16)
        has_high = np.zeros(num_chunks, dtype=bool)
        box_min = np.empty((num_chunks, d), dtype=np.float16)
        box_max = np.empty((num_chunks, d), dtype=np.float16)

        sent_offsets = np.zeros(num_chunks + 1, dtype=np.int32)

        for idx, ch in enumerate(all_chunks):
            s0, s1 = sent_slices[idx]
            p0, p1 = phrase_slices[idx]
            s_vecs = sent_vecs_all[s0:s1]
            p_vecs = phrase_vecs_all[p0:p1]
            sent_offsets[idx + 1] = s1

            mean_sv = _l2_normalize(s_vecs.mean(axis=0))
            v_doc[idx] = _l2_normalize(0.65 * chunk_vecs[idx] + 0.35 * mean_sv)

            cl, ch_vec, hh = compute_dct_harmonics(
                s_vecs,
                target_len=config.dct_resample_len,
                low_order=config.dct_low_order,
                high_end=config.dct_high_end,
            )
            c_low[idx] = cl.astype(np.float16)
            c_high[idx] = ch_vec.astype(np.float16)
            has_high[idx] = hh

            cloud_parts = [s_vecs, chunk_vecs[idx : idx + 1]]
            if p1 > p0:
                cloud_parts.append(p_vecs)
            cloud = np.vstack(cloud_parts)
            b_lo, b_hi = compute_box_bounds(cloud, quantile=config.box_quantile, margin=margin)
            box_min[idx] = b_lo.astype(np.float16)
            box_max[idx] = b_hi.astype(np.float16)

        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM chunks")
        conn.execute("DELETE FROM chunks_fts")
        conn.execute("DELETE FROM anchor_index")

        now_ts = time.time()
        doc_rows = []
        for doc_id, rel_path, doc_hash, meta, chunks in parsed_docs:
            law_title = str(meta.get("标题") or rel_path)
            cat = str(meta.get("效力等级") or rel_path.split(os.sep)[0])
            doc_rows.append((doc_id, rel_path, doc_hash, law_title, cat, len(chunks), now_ts))
        conn.executemany(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
            doc_rows,
        )

        chunk_rows = []
        fts_rows = []
        anc_rows = []
        for idx, ch in enumerate(all_chunks):
            chunk_rows.append(
                (
                    idx,
                    ch.chunk_id,
                    ch.doc_id,
                    ch.doc_path,
                    ch.law_title,
                    ch.law_short,
                    ch.category,
                    ch.hierarchy,
                    ch.article_no,
                    ch.text,
                    ch.raw_text,
                    json.dumps(ch.sentences, ensure_ascii=False),
                    json.dumps(ch.propositions, ensure_ascii=False),
                    json.dumps(ch.anchors, ensure_ascii=False),
                )
            )
            fts_rows.append((ch.chunk_id, tokenize_for_fts(ch.text)))
            for ak, aw in ch.anchors:
                anc_rows.append((ak, idx, float(aw)))

        conn.executemany(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            chunk_rows,
        )
        conn.executemany("INSERT INTO chunks_fts(chunk_id, tokens) VALUES (?, ?)", fts_rows)
        conn.executemany("INSERT INTO anchor_index VALUES (?, ?, ?)", anc_rows)
        conn.commit()

        np.savez_compressed(
            self.vec_path,
            v_doc=v_doc,
            c_low=c_low,
            c_high=c_high,
            has_high=has_high,
            box_min=box_min,
            box_max=box_max,
            global_std=global_std,
        )
        np.save(self.sent_vecs_path, sent_vecs_all.astype(np.float16))
        np.save(self.sent_offsets_path, sent_offsets)

        total_elapsed = time.time() - t0
        summary = self._update_build_meta(
            conn,
            extra={
                "num_sentences": len(all_sents),
                "num_phrases": len(all_phrases),
                "parse_sec": round(t_parse, 2),
                "encode_sec": round(t_enc, 2),
                "total_build_sec": round(total_elapsed, 2),
                "incremental_skipped": False,
            },
        )
        conn.close()
        return summary
