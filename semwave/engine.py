"""语义波弦三级精准检索引擎（L1 共振粗排 -> L2 包络覆盖与相位软融合 -> L3 验证器精排）。"""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
import jieba
import numpy as np
from sentence_transformers import CrossEncoder

from .anchors import extract_anchors
from .config import WaveConfig
from .encoder import WaveEncoder, compute_box_bounds, compute_dct_harmonics
from .parser import extract_key_phrases, split_sentences
from .phase import (
    LEGAL_ROLES,
    PHASE_STATE_LABELS,
    evaluate_phase_relation,
    parse_propositions,
    query_is_polarity_sensitive,
)
from .store import WaveIndexStore


@dataclass
class SearchHit:
    chunk_id: str
    row_idx: int
    law_title: str
    article_no: str
    hierarchy: str
    text: str
    score: float
    breakdown: Dict[str, Any] = field(default_factory=dict)


_CN_ORD_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _parse_law_version(law_title: str) -> Tuple[str, int, int]:
    """从法规标题中解析 (基础法名, 修订年份, 第几次修正)，用于通用最新生效版本优先。"""
    base = re.sub(r"[（(][^）)]*(?:d{4}|修正|修订|修改)[^）)]*[）)]", "", law_title).strip()
    years = re.findall(r"(?:19|20)d{2}", law_title)
    year = int(years[-1]) if years else 0
    m_ord = re.search(r"第([一二三四五六七八九十0-9]+)次", law_title)
    ord_num = 0
    if m_ord:
        tok = m_ord.group(1)
        ord_num = int(tok) if tok.isdigit() else _CN_ORD_MAP.get(tok, 0)
    return base, year, ord_num


def detect_query_intents(query: str, q_anchors: List[Tuple[str, float]]) -> List[str]:
    """多标签查询意图判定。"""
    intents: List[str] = []
    if q_anchors or any(w in query for w in ("第几条", "多少", "几日", "几年", "比例", "期限", "百分比", "万元", "金额")):
        intents.append("anchor")
    if query_is_polarity_sensitive(query):
        intents.append("polarity")
    if any(w in query for w in ("并且", "且", "同时", "以及", "需要满足", "哪些条件", "什么条件", "情形下", "同时具备")):
        intents.append("multi_req")
    if any(r in query for r in LEGAL_ROLES):
        intents.append("role")
    if not intents:
        intents.append("default")
    return intents


def split_query_requirements(query: str) -> List[str]:
    """将复合查询拆分为子需求点，用于 L2 要件点覆盖率计算。"""
    raw = re.split(r"[，,、；;]|(?:并且|而且|同时|以及|且|并|的情况下|情形下)", query)
    reqs = [r.strip("？?。！! ") for r in raw if len(r.strip("？?。！! ")) >= 4]
    if len(reqs) <= 1:
        reqs = extract_key_phrases(query, max_phrases=4)
    return reqs[:6] if reqs else [query]


def build_fts_query(query: str) -> str:
    """将中文自然语言查询转为 FTS5 OR 匹配串。"""
    stop = {"的", "了", "吗", "呢", "是", "在", "有", "和", "与", "或", "什么", "哪些", "如何", "怎么", "怎样", "请问", "规定"}
    toks = []
    for t in jieba.cut(query):
        t = re.sub(r"[^\w\u4e00-\u9fff]", "", t)
        if len(t) >= 2 and t not in stop:
            toks.append(f'"{t}"')
    if not toks:
        toks = [f'"{t}"' for t in jieba.cut(query) if re.sub(r"[^\w\u4e00-\u9fff]", "", t)]
    uniq = list(dict.fromkeys(toks))[:20]
    return " OR ".join(uniq)


class WaveSearchEngine:
    def __init__(self, index_dir: str, config: Optional[WaveConfig] = None):
        self.config = config or WaveConfig()
        self.store = WaveIndexStore(index_dir)
        self.encoder = WaveEncoder(self.config)
        self._reranker: Optional[CrossEncoder] = None
        self.conn: Optional[sqlite3.Connection] = None
        self.reload()

    def reload(self) -> None:
        """从磁盘加载（或热重载）SQLite 元数据与 NumPy 波弦矩阵。"""
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = sqlite3.connect(self.store.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row

        vecs = np.load(self.store.vec_path)
        self.v_doc = vecs["v_doc"].astype(np.float32)
        self.c_low = vecs["c_low"].astype(np.float32)
        self.c_high = vecs["c_high"].astype(np.float32)
        self.has_high = vecs["has_high"].astype(bool)
        self.box_min = vecs["box_min"].astype(np.float32)
        self.box_max = vecs["box_max"].astype(np.float32)
        self.global_std = vecs["global_std"].astype(np.float32)

        self.sent_vecs = np.load(self.store.sent_vecs_path).astype(np.float32)
        self.sent_offsets = np.load(self.store.sent_offsets_path)

        # 统计同法多版本（通用规则：按基础法名比较修订年份与修正次数）
        doc_versions: Dict[str, Tuple[str, int, int]] = {}
        max_ver_by_base: Dict[str, Tuple[int, int]] = {}
        count_by_base: Dict[str, int] = {}
        for drow in self.conn.execute("SELECT doc_id, law_title FROM documents"):
            base, yr, ord_n = _parse_law_version(drow["law_title"])
            doc_versions[drow["doc_id"]] = (base, yr, ord_n)
            count_by_base[base] = count_by_base.get(base, 0) + 1
            if base not in max_ver_by_base or (yr, ord_n) > max_ver_by_base[base]:
                max_ver_by_base[base] = (yr, ord_n)

        self.num_chunks = self.v_doc.shape[0]
        self.chunks_meta: List[Dict[str, Any]] = [None] * self.num_chunks  # type: ignore
        self.chunk_id_to_idx: Dict[str, int] = {}
        for row in self.conn.execute("SELECT * FROM chunks ORDER BY row_idx"):
            idx = row["row_idx"]
            base, yr, ord_n = doc_versions.get(row["doc_id"], (row["law_title"], 0, 0))
            is_latest = True
            if count_by_base.get(base, 1) > 1 and (yr, ord_n) < max_ver_by_base[base]:
                is_latest = False
            rec = {
                "row_idx": idx,
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "doc_path": row["doc_path"],
                "law_title": row["law_title"],
                "law_short": row["law_short"],
                "category": row["category"],
                "hierarchy": row["hierarchy"],
                "article_no": row["article_no"],
                "text": row["text"],
                "raw_text": row["raw_text"],
                "propositions": json.loads(row["phase_json"]),
                "anchors": json.loads(row["anchors_json"]),
                "is_latest_version": is_latest,
                "version_year": yr,
            }
            self.chunks_meta[idx] = rec
            self.chunk_id_to_idx[row["chunk_id"]] = idx

        # 内存构建锚点倒排加速查找
        self.anchor_inv: Dict[str, List[Tuple[int, float]]] = {}
        for row in self.conn.execute("SELECT anchor_key, row_idx, weight FROM anchor_index"):
            self.anchor_inv.setdefault(row["anchor_key"], []).append((row["row_idx"], row["weight"]))

    @property
    def reranker(self) -> CrossEncoder:
        if self._reranker is None:
            self._reranker = CrossEncoder(self.config.rerank_model, device="cpu")
        return self._reranker

    def preload_models(self) -> None:
        """预热嵌入模型与验证器模型（便于准确测量纯检索延迟）。"""
        _ = self.encoder.model
        _ = self.reranker

    def _bm25_scores(self, query: str, limit: int = 300) -> Tuple[np.ndarray, List[int]]:
        """返回全库归一化的 BM25 分数数组与按 BM25 排序的前 limit 个 row_idx。"""
        scores = np.zeros(self.num_chunks, dtype=np.float32)
        fts_q = build_fts_query(query)
        if not fts_q or self.conn is None:
            return scores, []
        try:
            rows = self.conn.execute(
                "SELECT chunk_id, bm25(chunks_fts) AS rank FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?",
                (fts_q, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            return scores, []
        if not rows:
            return scores, []

        raw_vals = np.array([-float(r["rank"]) for r in rows], dtype=np.float32)
        max_v = float(raw_vals.max()) if raw_vals.size > 0 else 1.0
        min_v = float(raw_vals.min()) if raw_vals.size > 0 else 0.0
        denom = max(max_v - min_v, 1e-6)
        top_indices: List[int] = []
        for r, rv in zip(rows, raw_vals):
            idx = self.chunk_id_to_idx.get(r["chunk_id"])
            if idx is not None:
                norm_s = 0.25 + 0.75 * ((rv - min_v) / denom) if len(rows) > 1 else 1.0
                scores[idx] = float(norm_s)
                top_indices.append(idx)
        return scores, top_indices

    def _anchor_scores(self, q_anchors: List[Tuple[str, float]]) -> np.ndarray:
        scores = np.zeros(self.num_chunks, dtype=np.float32)
        if not q_anchors:
            return scores
        total_w = sum(w for _, w in q_anchors)
        if total_w <= 0:
            return scores
        for ak, qw in q_anchors:
            postings = self.anchor_inv.get(ak)
            if postings:
                for row_idx, _ in postings:
                    scores[row_idx] += qw / total_w
        return np.clip(scores, 0.0, 1.0)

    def _make_hit(self, row_idx: int, score: float, breakdown: Optional[Dict[str, Any]] = None) -> SearchHit:
        m = self.chunks_meta[row_idx]
        return SearchHit(
            chunk_id=m["chunk_id"],
            row_idx=row_idx,
            law_title=m["law_title"],
            article_no=m["article_no"],
            hierarchy=m["hierarchy"],
            text=m["text"],
            score=float(score),
            breakdown=breakdown or {},
        )

    # ---------- 基线 1：纯 BM25 ----------
    def search_bm25(self, query: str, top_k: int = 10) -> List[SearchHit]:
        bm25_arr, top_indices = self._bm25_scores(query, limit=max(top_k * 2, 50))
        return [self._make_hit(idx, float(bm25_arr[idx]), {"s_bm25": round(float(bm25_arr[idx]), 4)}) for idx in top_indices[:top_k]]

    # ---------- 基线 2：单点余弦 ----------
    def search_cosine(self, query: str, top_k: int = 10) -> List[SearchHit]:
        qv = self.encoder.encode_texts([query], is_query=True)[0]
        sims = self.v_doc @ qv
        top_idx = np.argsort(-sims)[:top_k]
        return [self._make_hit(int(i), float(sims[i]), {"s_vec": round(float(sims[i]), 4)}) for i in top_idx]

    # ---------- 基线 3：单点余弦 + 同款 bge-reranker-base ----------
    def search_cosine_rerank(self, query: str, top_k: int = 10, recall_n: int = 20) -> List[SearchHit]:
        qv = self.encoder.encode_texts([query], is_query=True)[0]
        sims = self.v_doc @ qv
        cand_idx = np.argsort(-sims)[:recall_n]
        pairs = [(query, self.chunks_meta[int(i)]["text"]) for i in cand_idx]
        raw_rr = self.reranker.predict(pairs, show_progress_bar=False)
        rr_probs = [float(x) for x in raw_rr]
        scored = sorted(zip(cand_idx, rr_probs), key=lambda x: -x[1])
        return [
            self._make_hit(
                int(i),
                float(p),
                {"s_vec": round(float(sims[i]), 4), "s_rerank": round(float(p), 4)},
            )
            for i, p in scored[:top_k]
        ]

    # ---------- 完整语义波弦检索（支持消融配置） ----------
    def search_wave(self, query: str, top_k: int = 10, cfg_override: Optional[WaveConfig] = None) -> List[SearchHit]:
        cfg = cfg_override or self.config

        # 0. 查询波弦解析
        q_sents = split_sentences(query)
        q_reqs = split_query_requirements(query)
        q_anchors = extract_anchors(query) if cfg.use_anchor else []
        q_props = parse_propositions(query, is_query=True) if cfg.use_phase else []
        intents = detect_query_intents(query, q_anchors)

        batch_texts = [query] + q_sents + q_reqs
        batch_vecs = self.encoder.encode_texts(batch_texts, is_query=True)
        q_vec = batch_vecs[0]
        q_sent_vecs = batch_vecs[1 : 1 + len(q_sents)]
        q_req_vecs = batch_vecs[1 + len(q_sents) :]

        # 轨道 1：DCT 谐波
        q_clow, q_chigh, q_has_high = compute_dct_harmonics(
            q_sent_vecs,
            target_len=cfg.dct_resample_len,
            low_order=cfg.dct_low_order,
            high_end=cfg.dct_high_end,
        )

        # 轨道 3：Box 峰谷包络
        q_cloud = np.vstack([q_vec[None, :], q_sent_vecs, q_req_vecs])
        margin = cfg.box_margin_ratio * self.global_std
        q_bmin, q_bmax = compute_box_bounds(q_cloud, quantile=cfg.box_quantile, margin=margin)

        # ---------- L1：多通道共振粗排 ----------
        s_vec = np.maximum(0.0, self.v_doc @ q_vec)

        if cfg.use_dct:
            s_low = np.maximum(0.0, self.c_low @ q_clow)
            if q_has_high:
                s_high = np.where(self.has_high, np.maximum(0.0, self.c_high @ q_chigh), 0.0)
            else:
                s_high = np.zeros(self.num_chunks, dtype=np.float32)
        else:
            s_low = s_vec
            s_high = np.zeros(self.num_chunks, dtype=np.float32)

        if cfg.use_bm25:
            s_bm25, bm25_top = self._bm25_scores(query, limit=250)
        else:
            s_bm25, bm25_top = np.zeros(self.num_chunks, dtype=np.float32), []

        if cfg.use_anchor and q_anchors:
            s_anc = self._anchor_scores(q_anchors)
        else:
            s_anc = np.zeros(self.num_chunks, dtype=np.float32)

        w_sum = np.zeros(5, dtype=np.float32)
        for it in intents:
            w_sum += np.array(cfg.intent_weights.get(it, cfg.intent_weights["default"]), dtype=np.float32)
        w_low, w_high, w_vec, w_bm25, w_anc = (w_sum / len(intents)).tolist()

        if not cfg.use_dct or not q_has_high:
            w_high = 0.0
        if not cfg.use_bm25:
            w_bm25 = 0.0
        if not cfg.use_anchor or not q_anchors:
            w_anc = 0.0
        w_tot = max(w_low + w_high + w_vec + w_bm25 + w_anc, 1e-6)
        w_low, w_high, w_vec, w_bm25, w_anc = (
            w_low / w_tot, w_high / w_tot, w_vec / w_tot, w_bm25 / w_tot, w_anc / w_tot
        )

        energy = (
            w_low * s_low
            + w_high * s_high
            + w_vec * s_vec
            + w_bm25 * s_bm25
            + w_anc * s_anc
        )

        if cfg.use_energy_gate:
            bm25_exempt = np.zeros(self.num_chunks, dtype=bool)
            for idx in bm25_top[: cfg.bm25_exempt_top_m]:
                bm25_exempt[idx] = True
            passed = (energy >= cfg.energy_tau) | (s_anc > 0.0) | bm25_exempt
            cand_indices = np.where(passed)[0]
            if len(cand_indices) < 40:
                cand_indices = np.argsort(-energy)[: cfg.l1_top_n]
            else:
                order = np.argsort(-energy[cand_indices])[: cfg.l1_top_n]
                cand_indices = cand_indices[order]
        else:
            cand_indices = np.argsort(-energy)[: cfg.l1_top_n]

        # ---------- L2：峰谷包络非对称覆盖率 + 五态相位软融合 ----------
        eps = 1e-6
        q_span = (q_bmax - q_bmin) + eps
        a_E, a_comp, a_pur, a_req, a_ph = cfg.l2_alpha
        if not cfg.use_box:
            a_comp, a_pur, a_req = 0.0, 0.0, 0.0
        if not cfg.use_phase:
            a_ph = 0.0
        a_tot = max(a_E + a_comp + a_pur + a_req + a_ph, 1e-6)
        a_E, a_comp, a_pur, a_req, a_ph = (
            a_E / a_tot, a_comp / a_tot, a_pur / a_tot, a_req / a_tot, a_ph / a_tot
        )

        l2_records: List[Dict[str, Any]] = []
        for idx in cand_indices:
            i = int(idx)
            meta = self.chunks_meta[i]
            if cfg.use_box:
                d_bmin = self.box_min[i]
                d_bmax = self.box_max[i]
                inter = np.maximum(0.0, np.minimum(q_bmax, d_bmax) - np.maximum(q_bmin, d_bmin))
                comp = float(np.mean(inter / q_span))
                pur = float(np.mean(inter / ((d_bmax - d_bmin) + eps)))

                s0, s1 = int(self.sent_offsets[i]), int(self.sent_offsets[i + 1])
                d_svecs = self.sent_vecs[s0:s1]
                if d_svecs.shape[0] > 0 and q_req_vecs.shape[0] > 0:
                    sim_mat = q_req_vecs @ d_svecs.T
                    max_hits = sim_mat.max(axis=1)
                    hard_cov = float(np.mean(max_hits >= cfg.req_hit_threshold))
                    soft_cov = float(np.mean(np.maximum(0.0, max_hits)))
                    req_cov = 0.5 * hard_cov + 0.5 * soft_cov
                else:
                    req_cov = float(s_vec[i])
            else:
                comp, pur, req_cov = 0.0, 0.0, 0.0

            if cfg.use_phase:
                d_props = meta["propositions"]
                ph_state, pi_ph, ph_note = evaluate_phase_relation(query, q_props, d_props)
                ph_norm = 0.5 * (pi_ph + 1.0)
            else:
                ph_state, pi_ph, ph_note, ph_norm = "none", 0.0, "已关闭相位轨", 0.5

            s2 = (
                a_E * float(energy[i])
                + a_comp * comp
                + a_pur * pur
                + a_req * req_cov
                + a_ph * ph_norm
            )
            # 温和软调整：避免在 L2 阶段把潜在正解误杀出 L3 候选池
            if cfg.use_phase and ph_state == "polarity_conflict":
                s2 -= cfg.l2_phase_conflict_penalty
            elif cfg.use_phase and ph_state == "role_conflict":
                s2 -= cfg.l2_role_conflict_penalty

            # 同法多版本时温和优先最新生效版本（除非查询显式指定旧年份）
            ver_pen = 0.0
            if not meta["is_latest_version"]:
                yr_str = str(meta["version_year"]) if meta["version_year"] > 0 else ""
                if not yr_str or yr_str not in query:
                    ver_pen = cfg.older_version_penalty
                    s2 -= ver_pen

            l2_records.append(
                {
                    "row_idx": i,
                    "E": float(energy[i]),
                    "s_low": float(s_low[i]),
                    "s_high": float(s_high[i]),
                    "s_vec": float(s_vec[i]),
                    "s_bm25": float(s_bm25[i]),
                    "s_anc": float(s_anc[i]),
                    "comp": comp,
                    "pur": pur,
                    "req_cov": req_cov,
                    "phase_state": ph_state,
                    "pi_ph": pi_ph,
                    "phase_note": ph_note,
                    "ver_pen": ver_pen,
                    "s2": s2,
                    "intents": intents,
                    "q_anchors": [ak for ak, _ in q_anchors],
                }
            )

        l2_records.sort(key=lambda r: -r["s2"])
        l2_top = l2_records[: cfg.l2_top_n]

        # ---------- L3：本地离线验证器精排 + 软相位加权 ----------
        if cfg.use_l3 and l2_top:
            pairs = [(query, self.chunks_meta[r["row_idx"]]["text"]) for r in l2_top]
            raw_rr = self.reranker.predict(pairs, show_progress_bar=False)
            for r, rr_raw in zip(l2_top, raw_rr):
                rr_prob = float(rr_raw)
                r["s_rerank"] = rr_prob
                final_s = cfg.l3_rerank_weight * rr_prob + cfg.l3_l2_weight * r["s2"]
                if cfg.use_phase:
                    if r["phase_state"] == "polarity_conflict":
                        final_s -= cfg.phase_conflict_penalty
                    elif r["phase_state"] == "role_conflict":
                        final_s -= cfg.role_conflict_penalty
                    elif r["phase_state"] == "exception_hit":
                        final_s += cfg.exception_hit_bonus
                    elif r["phase_state"] == "consistent":
                        final_s += cfg.phase_consistent_bonus
                if r["ver_pen"] > 0:
                    final_s -= r["ver_pen"]
                r["final_score"] = final_s
        else:
            for r in l2_top:
                r["s_rerank"] = None
                r["final_score"] = r["s2"]

        l2_top.sort(key=lambda r: -r["final_score"])

        hits: List[SearchHit] = []
        for r in l2_top[:top_k]:
            meta = self.chunks_meta[r["row_idx"]]
            bd = {
                "intents": r["intents"],
                "q_anchors": r["q_anchors"],
                "E_l1": round(r["E"], 4),
                "s_low": round(r["s_low"], 4),
                "s_high": round(r["s_high"], 4),
                "s_vec": round(r["s_vec"], 4),
                "s_bm25": round(r["s_bm25"], 4),
                "s_anc": round(r["s_anc"], 4),
                "Comp": round(r["comp"], 4),
                "Pur": round(r["pur"], 4),
                "ReqCov": round(r["req_cov"], 4),
                "phase_state": r["phase_state"],
                "phase_label": PHASE_STATE_LABELS.get(r["phase_state"], "中性匹配"),
                "phase_note": r["phase_note"],
                "is_latest_version": meta["is_latest_version"],
                "category": meta["category"],
                "S_l2": round(r["s2"], 4),
                "S_l3": round(r["s_rerank"], 4) if r["s_rerank"] is not None else None,
            }
            hits.append(self._make_hit(r["row_idx"], r["final_score"], bd))
        return hits
