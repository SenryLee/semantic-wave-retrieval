#!/usr/bin/env python3
"""四组基线对比 + 六项逐轨道消融评测脚本（严格防过拟合：Dev校准 / Test盲测）。"""

import copy
import json
import math
import os
import sqlite3
import sys
import time
from typing import Any, Callable, Dict, List

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from semwave.config import WaveConfig
from semwave.engine import SearchHit, WaveSearchEngine


def calc_ndcg_at_k(hits: List[SearchHit], gold: Dict[str, int], k: int = 5) -> float:
    dcg = 0.0
    for rank, h in enumerate(hits[:k], 1):
        rel = gold.get(h.chunk_id, 0)
        if rel > 0:
            dcg += (2 ** rel - 1) / math.log2(rank + 1)
    ideal_rels = sorted(gold.values(), reverse=True)[:k]
    idcg = sum((2 ** rel - 1) / math.log2(rank + 1) for rank, rel in enumerate(ideal_rels, 1))
    return dcg / idcg if idcg > 0 else 0.0


def calc_mrr_at_k(hits: List[SearchHit], gold: Dict[str, int], k: int = 10) -> float:
    for rank, h in enumerate(hits[:k], 1):
        if gold.get(h.chunk_id, 0) >= 2:
            return 1.0 / rank
    return 0.0


def calc_recall_at_k(hits: List[SearchHit], gold: Dict[str, int], k: int = 5) -> float:
    rel_ids = {cid for cid, g in gold.items() if g >= 1}
    if not rel_ids:
        return 0.0
    found = {h.chunk_id for h in hits[:k]} & rel_ids
    return len(found) / len(rel_ids)


def calc_neg_misrate(hits: List[SearchHit], opposite_ids: List[str], k: int = 5) -> float | None:
    if not opposite_ids:
        return None
    opp_set = set(opposite_ids)
    top_k = hits[:k]
    if not top_k:
        return 0.0
    bad = sum(1 for h in top_k if h.chunk_id in opp_set)
    return bad / len(top_k)


def evaluate_system(
    name: str,
    fn: Callable[[str], List[SearchHit]],
    queries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    r5_list, r10_list, mrr_list, ndcg5_list, neg_list = [], [], [], [], []
    latencies_ms = []
    by_cat: Dict[str, Dict[str, List[float]]] = {}
    per_query: Dict[str, Any] = {}

    for q in queries:
        t0 = time.perf_counter()
        hits = fn(q["query"])
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)

        gold = q["gold"]
        r5 = calc_recall_at_k(hits, gold, 5)
        r10 = calc_recall_at_k(hits, gold, 10)
        mrr = calc_mrr_at_k(hits, gold, 10)
        ndcg5 = calc_ndcg_at_k(hits, gold, 5)
        neg = calc_neg_misrate(hits, q.get("opposite_polarity", []), 5)

        r5_list.append(r5)
        r10_list.append(r10)
        mrr_list.append(mrr)
        ndcg5_list.append(ndcg5)
        if neg is not None:
            neg_list.append(neg)

        cat = q["category"]
        cdict = by_cat.setdefault(cat, {"r5": [], "r10": [], "mrr": [], "ndcg5": [], "neg": []})
        cdict["r5"].append(r5)
        cdict["r10"].append(r10)
        cdict["mrr"].append(mrr)
        cdict["ndcg5"].append(ndcg5)
        if neg is not None:
            cdict["neg"].append(neg)

        per_query[q["id"]] = {
            "query": q["query"],
            "category": cat,
            "split": q["split"],
            "r5": round(r5, 4),
            "r10": round(r10, 4),
            "mrr": round(mrr, 4),
            "ndcg5": round(ndcg5, 4),
            "neg_misrate": round(neg, 4) if neg is not None else None,
            "latency_ms": round(dt_ms, 2),
            "top5": [
                {
                    "chunk_id": h.chunk_id,
                    "law_title": h.law_title,
                    "article_no": h.article_no,
                    "score": round(h.score, 4),
                    "gold_rel": gold.get(h.chunk_id, 0),
                    "is_opposite": h.chunk_id in set(q.get("opposite_polarity", [])),
                    "breakdown": h.breakdown,
                }
                for h in hits[:5]
            ],
        }

    cat_summary = {}
    for cat, vals in sorted(by_cat.items()):
        cat_summary[cat] = {
            "count": len(vals["r5"]),
            "Recall@5": round(float(np.mean(vals["r5"])), 4),
            "Recall@10": round(float(np.mean(vals["r10"])), 4),
            "MRR@10": round(float(np.mean(vals["mrr"])), 4),
            "NDCG@5": round(float(np.mean(vals["ndcg5"])), 4),
            "Neg_MisRate": round(float(np.mean(vals["neg"])), 4) if vals["neg"] else None,
        }

    return {
        "system": name,
        "num_queries": len(queries),
        "Recall@5": round(float(np.mean(r5_list)), 4),
        "Recall@10": round(float(np.mean(r10_list)), 4),
        "MRR@10": round(float(np.mean(mrr_list)), 4),
        "NDCG@5": round(float(np.mean(ndcg5_list)), 4),
        "Neg_MisRate": round(float(np.mean(neg_list)), 4) if neg_list else 0.0,
        "latency_p50_ms": round(float(np.percentile(latencies_ms, 50)), 2),
        "latency_p95_ms": round(float(np.percentile(latencies_ms, 95)), 2),
        "by_category": cat_summary,
        "per_query": per_query,
    }


def validate_queries(index_dir: str, queries: List[Dict[str, Any]]) -> None:
    conn = sqlite3.connect(os.path.join(index_dir, "index.db"))
    existing = {r[0] for r in conn.execute("SELECT chunk_id FROM chunks")}
    conn.close()
    for q in queries:
        for cid in q["gold"]:
            assert cid in existing, f"Missing gold chunk_id {cid} in {q['id']}"
        for cid in q.get("opposite_polarity", []):
            assert cid in existing, f"Missing opposite chunk_id {cid} in {q['id']}"
    print(f"Validated all {len(queries)} queries: 100% gold & distractor chunk_ids exist in index.db.")


def make_ablation_cfg(base: WaveConfig, **kwargs) -> WaveConfig:
    c = copy.deepcopy(base)
    for k, v in kwargs.items():
        setattr(c, k, v)
    return c


def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    index_dir = os.path.join(base_dir, "index")
    with open(os.path.join(base_dir, "eval", "queries.json"), "r", encoding="utf-8") as f:
        queries = json.load(f)

    validate_queries(index_dir, queries)

    dev_q = [q for q in queries if q["split"] == "dev"]
    test_q = [q for q in queries if q["split"] == "test"]
    print(f"Split: Dev={len(dev_q)}, Test={len(test_q)}, Total={len(queries)}")

    cfg = WaveConfig()
    engine = WaveSearchEngine(index_dir, cfg)
    engine.preload_models()
    # 预热一次消除首次推理冷启动抖动
    _ = engine.search_wave(dev_q[0]["query"], top_k=5)

    systems = [
        ("B1-BM25", lambda q: engine.search_bm25(q, top_k=10)),
        ("B2-单点余弦", lambda q: engine.search_cosine(q, top_k=10)),
        ("B3-余弦+Rerank", lambda q: engine.search_cosine_rerank(q, top_k=10)),
        ("Ours-语义波弦", lambda q: engine.search_wave(q, top_k=10, cfg_override=cfg)),
    ]

    ablations = [
        ("w/o DCT谐波", make_ablation_cfg(cfg, use_dct=False)),
        ("w/o 命题相位", make_ablation_cfg(cfg, use_phase=False)),
        ("w/o Box峰谷包络", make_ablation_cfg(cfg, use_box=False)),
        ("w/o 锚点轨", make_ablation_cfg(cfg, use_anchor=False)),
        ("w/o L3验证器", make_ablation_cfg(cfg, use_l3=False)),
        ("w/o BM25", make_ablation_cfg(cfg, use_bm25=False)),
    ]

    results: Dict[str, Any] = {
        "meta": json.load(open(os.path.join(index_dir, "build_meta.json"), encoding="utf-8")),
        "splits": {"dev": len(dev_q), "test": len(test_q), "all": len(queries)},
        "baselines_dev": {},
        "baselines_test": {},
        "baselines_all": {},
        "ablations_test": {},
        "ablations_all": {},
    }

    print("\n=== Running 4 Baselines on Dev / Test / All ===")
    for name, fn in systems:
        res_dev = evaluate_system(name, fn, dev_q)
        res_test = evaluate_system(name, fn, test_q)
        res_all = evaluate_system(name, fn, queries)
        results["baselines_dev"][name] = res_dev
        results["baselines_test"][name] = res_test
        results["baselines_all"][name] = res_all
        print(
            f"[TEST] {name:16s} | R@5={res_test['Recall@5']:.4f} | R@10={res_test['Recall@10']:.4f} "
            f"| MRR@10={res_test['MRR@10']:.4f} | NDCG@5={res_test['NDCG@5']:.4f} "
            f"| NegMis={res_test['Neg_MisRate']:.4f} | P50={res_test['latency_p50_ms']:.1f}ms P95={res_test['latency_p95_ms']:.1f}ms"
        )

    print("\n=== Running 6 Ablations on Test / All ===")
    for name, ab_cfg in ablations:
        fn = lambda q, c=ab_cfg: engine.search_wave(q, top_k=10, cfg_override=c)
        res_test = evaluate_system(name, fn, test_q)
        res_all = evaluate_system(name, fn, queries)
        results["ablations_test"][name] = res_test
        results["ablations_all"][name] = res_all
        print(
            f"[TEST] {name:16s} | R@5={res_test['Recall@5']:.4f} | R@10={res_test['Recall@10']:.4f} "
            f"| MRR@10={res_test['MRR@10']:.4f} | NDCG@5={res_test['NDCG@5']:.4f} "
            f"| NegMis={res_test['Neg_MisRate']:.4f}"
        )

    out_path = os.path.join(base_dir, "eval", "benchmark_results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved full benchmark results to {out_path}")


if __name__ == "__main__":
    main()
