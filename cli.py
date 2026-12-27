#!/usr/bin/env python3
"""语义波弦精准检索引擎命令行接口（CLI）。"""

import argparse
import json
import os
import sys
import time

from semwave.config import WaveConfig


def cmd_verify(args):
    from semwave.execution import Invalid, Limit, verify_json
    from semwave.execution.contracts import MAX_INPUT_BYTES

    try:
        if args.request == "-":
            raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        else:
            with open(args.request, "rb") as stream:
                raw = stream.read(MAX_INPUT_BYTES + 1)
        report = verify_json(raw)
    except (OSError, Invalid, Limit) as exc:
        code, label = (3, "LIMIT") if isinstance(exc, Limit) else (2, "INVALID")
        print(json.dumps({"error": label, "detail": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return code
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_build(args):
    from semwave.encoder import WaveEncoder
    from semwave.store import WaveIndexStore

    cfg = WaveConfig()
    store = WaveIndexStore(args.index)
    encoder = WaveEncoder(cfg)
    summary = store.build_from_directory(
        corpus_dir=args.corpus,
        config=cfg,
        encoder=encoder,
        force_rebuild=args.force,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def cmd_query(args):
    from semwave.engine import WaveSearchEngine

    cfg = WaveConfig()
    if args.no_l3:
        cfg.use_l3 = False
    engine = WaveSearchEngine(args.index, cfg)
    t0 = time.time()
    hits = engine.search_wave(args.q, top_k=args.top_k)
    elapsed_ms = (time.time() - t0) * 1000
    print(f"查询：{args.q}  （耗时 {elapsed_ms:.1f} ms）")
    print("=" * 72)
    for rank, h in enumerate(hits, 1):
        bd = h.breakdown
        print(f"[{rank}] {h.chunk_id} | 《{h.law_title}》 {h.article_no} | 综合分={h.score:.4f}")
        print(
            f"    L1={bd.get('E_l1')} (低频={bd.get('s_low')}, 高频={bd.get('s_high')}, "
            f"单点={bd.get('s_vec')}, BM25={bd.get('s_bm25')}, 锚点={bd.get('s_anc')})"
        )
        print(
            f"    L2={bd.get('S_l2')} (覆盖完整性={bd.get('Comp')}, 纯度={bd.get('Pur')}, "
            f"要件覆盖={bd.get('ReqCov')}) | 相位={bd.get('phase_state')} ({bd.get('phase_note')}) | L3={bd.get('S_l3')}"
        )
        snippet = h.text.replace(chr(10), " ")[:180]
        print(f"    正文：{snippet}{'...' if len(h.text) > 180 else ''}")
        print("-" * 72)


def cmd_compare(args):
    from semwave.engine import WaveSearchEngine

    cfg = WaveConfig()
    engine = WaveSearchEngine(args.index, cfg)
    systems = [
        ("B1-BM25", lambda q: engine.search_bm25(q, args.top_k)),
        ("B2-单点余弦", lambda q: engine.search_cosine(q, args.top_k)),
        ("B3-余弦+Rerank", lambda q: engine.search_cosine_rerank(q, args.top_k)),
        ("Ours-语义波弦", lambda q: engine.search_wave(q, args.top_k)),
    ]
    print(f"并排对比查询：{args.q}")
    print("=" * 72)
    for name, fn in systems:
        t0 = time.time()
        hits = fn(args.q)
        ms = (time.time() - t0) * 1000
        print(f"\n>>> {name} ({ms:.1f} ms)")
        for rank, h in enumerate(hits, 1):
            extra = ""
            if name.startswith("Ours"):
                extra = f" | 相位={h.breakdown.get('phase_state')} | 覆盖={h.breakdown.get('Comp')}"
            print(f"  {rank}. [{h.chunk_id}] 《{h.law_title}》 {h.article_no} (分={h.score:.4f}{extra})")
            print(f"     {h.text.replace(chr(10), ' ')[:110]}...")


BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    parser = argparse.ArgumentParser(description="语义波弦检索与结构化规则核验")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_verify = sub.add_parser("verify", help="核验一条 v3.1 结构化命题，输出四态结论和最小证据路径")
    p_verify.add_argument("request", nargs="?", default="-", help="UTF-8 JSON 文件，默认从标准输入读取")
    p_verify.set_defaults(func=cmd_verify)

    p_build = sub.add_parser("build", help="批量导入法规语料并构建波弦索引")
    p_build.add_argument("--corpus", default=os.path.join(BASE_DIR, "sample-laws"), help="法规 Markdown 目录")
    p_build.add_argument("--index", default=os.path.join(BASE_DIR, "index"), help="索引输出目录")
    p_build.add_argument("--force", action="store_true", help="强制全量重建")
    p_build.set_defaults(func=cmd_build)

    p_query = sub.add_parser("query", help="执行语义波弦检索并展示各轨道证据分解")
    p_query.add_argument("q", help="查询文本")
    p_query.add_argument("--index", default=os.path.join(BASE_DIR, "index"), help="索引目录")
    p_query.add_argument("--top-k", type=int, default=5, help="返回条数")
    p_query.add_argument("--no-l3", action="store_true", help="关闭 L3 交叉编码器验证")
    p_query.set_defaults(func=cmd_query)

    p_cmp = sub.add_parser("compare", help="并排对比四组检索系统")
    p_cmp.add_argument("q", help="查询文本")
    p_cmp.add_argument("--index", default=os.path.join(BASE_DIR, "index"), help="索引目录")
    p_cmp.add_argument("--top-k", type=int, default=5, help="返回条数")
    p_cmp.set_defaults(func=cmd_compare)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
