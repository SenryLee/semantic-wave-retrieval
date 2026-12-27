#!/usr/bin/env python3
"""语义波弦精准检索引擎 Phase 2 本地可解释 Web 演示服务（FastAPI）。"""

import json
import os
import re
import sqlite3
import sys
import time
from threading import Lock
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from semwave.config import WaveConfig
from semwave.execution import Invalid, Limit, verify_json
from semwave.execution.contracts import MAX_INPUT_BYTES

if TYPE_CHECKING:
    from semwave.engine import SearchHit, WaveSearchEngine

INDEX_DIR = os.path.join(BASE_DIR, "index")
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
STATIC_DIR = os.path.join(BASE_DIR, "web", "static")
BENCHMARK_PATH = os.path.join(BASE_DIR, "eval", "benchmark_results.json")

os.makedirs(UPLOADS_DIR, exist_ok=True)

app = FastAPI(title="语义波弦精准检索引擎 Demo", version="1.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_engine: Optional["WaveSearchEngine"] = None
_engine_lock = Lock()


def _indexed() -> bool:
    files = ("index.db", "vectors.npz", "sent_vecs.npy", "sent_offsets.npy")
    return all(os.path.isfile(os.path.join(INDEX_DIR, name)) for name in files)


def get_engine() -> "WaveSearchEngine":
    """首次使用检索时加载模型。独立核验路径无需索引和神经网络。"""
    global _engine
    with _engine_lock:
        if _engine is None:
            if not _indexed():
                raise HTTPException(status_code=503, detail="检索索引尚未构建，请先运行 python cli.py build")
            from semwave.engine import WaveSearchEngine

            engine = WaveSearchEngine(INDEX_DIR, WaveConfig())
            engine.preload_models()
            _engine = engine
        return _engine


def _serialize_hit(hit: "SearchHit", rank: int) -> Dict[str, Any]:
    return {
        "rank": rank,
        "chunk_id": hit.chunk_id,
        "law_title": hit.law_title,
        "article_no": hit.article_no,
        "hierarchy": hit.hierarchy,
        "text": hit.text,
        "score": round(float(hit.score), 4),
        "breakdown": hit.breakdown,
    }


@app.get("/")
def index_page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/lab", include_in_schema=False)
def lab_page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "lab.html"))


@app.get("/api/lab/examples/{name}")
def lab_example(name: str) -> FileResponse:
    """只允许读取随仓库发布的测试请求。"""
    if name not in {"room", "conflict", "partial", "bundles", "amount"}:
        raise HTTPException(404, detail="找不到该示例")
    return FileResponse(os.path.join(BASE_DIR, "examples", "claims", name + ".json"),
                        media_type="application/json")


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    if _engine is None and not _indexed():
        return {"status": "verification_only", "num_chunks": 0, "models_loaded": False, "version": "1.1.0"}
    eng = get_engine()
    return {
        "status": "ok",
        "num_chunks": eng.num_chunks,
        "models_loaded": True,
        "version": "1.1.0",
    }


@app.post(
    "/api/verify",
    openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": {"type": "object", "description": "v3.1 核验请求"}}
    }}},
)
async def api_verify(request: Request) -> Dict[str, Any]:
    """核验已解析的单条命题。保留原始字节以检测重复键和不精确的数字。"""
    media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media != "application/json":
        raise HTTPException(415, detail="请使用 application/json")
    raw = bytearray()
    try:
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_INPUT_BYTES:
                raise Limit("输入长度超限")
            raw.extend(chunk)
        return await run_in_threadpool(verify_json, bytes(raw))
    except Invalid as exc:
        raise HTTPException(422, detail={"error": "INVALID", "message": str(exc)}) from exc
    except Limit as exc:
        raise HTTPException(413, detail={"error": "LIMIT", "message": str(exc)}) from exc


@app.get("/api/stats")
def api_stats(
    q: str = Query(default="", description="按法规标题筛选"),
    category: str = Query(default="", description="按效力类别筛选"),
) -> Dict[str, Any]:
    eng = get_engine()
    meta_path = eng.store.meta_path
    meta: Dict[str, Any] = {}
    if os.path.exists(meta_path):
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)

    conn = sqlite3.connect(eng.store.db_path)
    conn.row_factory = sqlite3.Row
    sql = "SELECT doc_id, doc_path, law_title, category, chunk_count, updated_at FROM documents WHERE 1=1"
    params: List[Any] = []
    if q.strip():
        sql += " AND law_title LIKE ?"
        params.append(f"%{q.strip()}%")
    if category.strip():
        sql += " AND category = ?"
        params.append(category.strip())
    sql += " ORDER BY category, law_title"
    docs = [dict(r) for r in conn.execute(sql, params).fetchall()]
    categories = [r[0] for r in conn.execute("SELECT DISTINCT category FROM documents ORDER BY category").fetchall()]
    conn.close()

    return {
        "meta": meta,
        "categories": categories,
        "documents": docs,
        "filtered_count": len(docs),
    }


@app.get("/api/search")
def api_search(
    q: str = Query(..., min_length=1, description="法律检索查询文本"),
    mode: str = Query(default="wave", pattern="^(wave|compare)$"),
    top_k: int = Query(default=5, ge=1, le=20),
    use_l3: bool = Query(default=True),
) -> Dict[str, Any]:
    query_text = q.strip()
    if not query_text:
        raise HTTPException(status_code=400, detail="查询文本不能为空")

    eng = get_engine()
    cfg = WaveConfig(use_l3=use_l3)

    t0 = time.perf_counter()
    wave_hits = eng.search_wave(query_text, top_k=top_k, cfg_override=cfg)
    wave_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    intents = wave_hits[0].breakdown.get("intents", []) if wave_hits else []
    q_anchors = wave_hits[0].breakdown.get("q_anchors", []) if wave_hits else []

    if mode == "wave":
        return {
            "query": query_text,
            "mode": "wave",
            "use_l3": use_l3,
            "latency_ms": wave_ms,
            "intents": intents,
            "q_anchors": q_anchors,
            "hits": [_serialize_hit(h, i + 1) for i, h in enumerate(wave_hits)],
        }

    t1 = time.perf_counter()
    b3_hits = eng.search_cosine_rerank(query_text, top_k=top_k)
    b3_ms = round((time.perf_counter() - t1) * 1000.0, 1)

    return {
        "query": query_text,
        "mode": "compare",
        "use_l3": use_l3,
        "intents": intents,
        "q_anchors": q_anchors,
        "ours": {
            "latency_ms": wave_ms,
            "hits": [_serialize_hit(h, i + 1) for i, h in enumerate(wave_hits)],
        },
        "b3": {
            "latency_ms": b3_ms,
            "hits": [_serialize_hit(h, i + 1) for i, h in enumerate(b3_hits)],
        },
    }


@app.post("/api/upload")
async def api_upload(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="请至少选择一个 .md 或 .txt 文件")

    eng = await run_in_threadpool(get_engine)
    saved_paths: List[str] = []
    for uf in files:
        fname = os.path.basename(uf.filename or "")
        if not fname or not fname.lower().endswith((".md", ".txt")):
            raise HTTPException(status_code=400, detail=f"不支持的文件格式：{fname}（仅支持 .md / .txt）")
        safe_name = re.sub(r"[^\w\u4e00-\u9fff.\-()（） ]+", "_", fname)
        dst = os.path.join(UPLOADS_DIR, safe_name)
        data = await uf.read()
        with open(dst, "wb") as f:
            f.write(data)
        saved_paths.append(dst)

    res = eng.store.ingest_files(saved_paths, UPLOADS_DIR, eng.config, eng.encoder)
    eng.reload()
    return {
        "status": "ok",
        "files": [os.path.basename(p) for p in saved_paths],
        **res,
    }


@app.get("/api/benchmark")
def api_benchmark() -> Dict[str, Any]:
    if not os.path.exists(BENCHMARK_PATH):
        raise HTTPException(status_code=404, detail="未找到评测结果文件 eval/benchmark_results.json")
    with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)

    def _strip_per_query(group: Dict[str, Any]) -> Dict[str, Any]:
        out = {}
        for k, v in group.items():
            out[k] = {mk: mv for mk, mv in v.items() if mk != "per_query"}
        return out

    # 提取重点典型案例（供评测看板交互展开）
    featured_ids = [
        ("A05", "v1.1 修复验证", "数量边界词脱敏：不再将「不得少于/不得超过」误判为禁止，MRR 从 0.20 跃升至 1.00"),
        ("D05", "波弦胜出 B3", "DCT 主题共振 + Box 包络覆盖，将《电子商务法》第38条精准排至 Top-1（B3 误排第45条）"),
        ("D04", "波弦胜出 B3", "锚点轨 + Box 覆盖在 Top-2 完整召回生态环境侵权举证配套条文（Recall@5 1.00 vs 0.50）"),
        ("B05", "反极性零误判", "命题相位护栏识别格式条款无效同相条款并过滤反极性干扰（误判率 0% vs B3 20%）"),
        ("B08", "诚实短板拆解", "子句复合极性已消除 polarity_conflict，剩余为主宾语表层词序角色混淆（未对 Test 特判）"),
    ]
    ours_test_pq = raw.get("baselines_test", {}).get("Ours-语义波弦", {}).get("per_query", {})
    b3_test_pq = raw.get("baselines_test", {}).get("B3-余弦+Rerank", {}).get("per_query", {})

    cases = []
    for qid, tag, note in featured_ids:
        if qid in ours_test_pq and qid in b3_test_pq:
            o = ours_test_pq[qid]
            b = b3_test_pq[qid]
            cases.append({
                "id": qid,
                "tag": tag,
                "note": note,
                "query": o["query"],
                "category": o["category"],
                "ours": {
                    "r5": o["r5"],
                    "mrr": o["mrr"],
                    "ndcg5": o["ndcg5"],
                    "neg_misrate": o["neg_misrate"],
                    "top3": o["top5"][:3],
                },
                "b3": {
                    "r5": b["r5"],
                    "mrr": b["mrr"],
                    "ndcg5": b["ndcg5"],
                    "neg_misrate": b["neg_misrate"],
                    "top3": b["top5"][:3],
                },
            })

    return {
        "meta": raw.get("meta", {}),
        "splits": raw.get("splits", {}),
        "baselines_test": _strip_per_query(raw.get("baselines_test", {})),
        "baselines_dev": _strip_per_query(raw.get("baselines_dev", {})),
        "baselines_all": _strip_per_query(raw.get("baselines_all", {})),
        "ablations_test": _strip_per_query(raw.get("ablations_test", {})),
        "cases": cases,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("web.server:app", host="127.0.0.1", port=8088, reload=False)
