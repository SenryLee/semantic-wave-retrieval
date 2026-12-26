#!/usr/bin/env python3
"""生成四组基线对比与逐轨道消融实验中文可视化图表。"""

import json
import os
import shutil
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# 配置中文字体（Noto Sans CJK SC）
plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(BASE_DIR, "eval", "benchmark_results.json"), "r", encoding="utf-8") as f:
    data = json.load(f)

bt = data["baselines_test"]
at = data["ablations_test"]

fig, axes = plt.subplots(1, 2, figsize=(15.5, 6.2), dpi=180)
fig.patch.set_facecolor("#FFFFFF")

# ---------- 左图：四组基线在 Test 盲测集（20条）核心指标对比 ----------
ax1 = axes[0]
systems = ["B1-BM25", "B2-单点余弦", "B3-余弦+Rerank", "Ours-语义波弦"]
labels_short = ["B1\n纯BM25", "B2\n单点余弦", "B3\n余弦+Rerank", "Ours\n语义波弦Demo"]
metrics = ["Recall@5", "MRR@10", "NDCG@5", "Neg_MisRate"]
metric_names = ["Recall@5 (越高越好)", "MRR@10 (越高越好)", "NDCG@5 (越高越好)", "否定/例外误判率 (越低越好)"]
colors = ["#4C78A8", "#72B7B2", "#54A24B", "#E45756"]

x = np.arange(len(systems))
width = 0.19

for idx, (m, mname, col) in enumerate(zip(metrics, metric_names, colors)):
    vals = [bt[s][m] for s in systems]
    offset = (idx - 1.5) * width
    bars = ax1.bar(x + offset, vals, width, label=mname, color=col, edgecolor="white", linewidth=0.6)
    for bar, v in zip(bars, vals):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            v + 0.015,
            f"{v:.2f}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold" if (m == "Neg_MisRate" and v == min(vals)) else "normal",
            color="#222222",
        )

ax1.set_xticks(x)
ax1.set_xticklabels(labels_short, fontsize=10)
ax1.set_ylim(0, 1.13)
ax1.set_ylabel("指标得分 / 比例", fontsize=10.5)
ax1.set_title("图 A：Test 盲测集（20 条）四组基线核心指标对比", fontsize=12, fontweight="bold", pad=12)
ax1.grid(axis="y", linestyle="--", alpha=0.35)
ax1.set_axisbelow(True)
ax1.spines["top"].set_visible(False)
ax1.spines["right"].set_visible(False)
ax1.legend(loc="upper center", bbox_to_anchor=(0.5, -0.13), ncol=2, frameon=False, fontsize=9)

# ---------- 右图：逐轨道消融实验（相对完整波弦系统的指标变化 Δ） ----------
ax2 = axes[1]
full_ours = bt["Ours-语义波弦"]
ab_names = [
    "w/o BM25",
    "w/o DCT谐波",
    "w/o 锚点轨",
    "w/o Box峰谷包络",
    "w/o L3验证器",
    "w/o 命题相位",
]
ab_labels = [
    "去 BM25",
    "去 DCT谐波",
    "去 锚点轨",
    "去 Box包络",
    "去 L3验证器",
    "去 命题相位",
]

y = np.arange(len(ab_names))
h = 0.25

d_r5 = [at[k]["Recall@5"] - full_ours["Recall@5"] for k in ab_names]
d_mrr = [at[k]["MRR@10"] - full_ours["MRR@10"] for k in ab_names]
d_neg = [at[k]["Neg_MisRate"] - full_ours["Neg_MisRate"] for k in ab_names]

b1 = ax2.barh(y + h, d_r5, h, label="Δ Recall@5（负值=该轨贡献正向召回）", color="#4C78A8")
b2 = ax2.barh(y, d_mrr, h, label="Δ MRR@10（负值=该轨贡献正向排序）", color="#72B7B2")
b3 = ax2.barh(y - h, d_neg, h, label="Δ 否定误判率（正值=该轨抑制误判）", color="#E45756")

ax2.axvline(0, color="#333333", linewidth=1.0)
for bars in (b1, b2, b3):
    for bar in bars:
        w = bar.get_width()
        if abs(w) >= 0.004:
            ha = "left" if w >= 0 else "right"
            pad = 0.004 if w >= 0 else -0.004
            ax2.text(
                w + pad,
                bar.get_y() + bar.get_height() / 2,
                f"{w:+.3f}",
                va="center",
                ha=ha,
                fontsize=8.2,
                color="#222222",
            )

ax2.set_yticks(y)
ax2.set_yticklabels(ab_labels, fontsize=10)
ax2.set_xlim(-0.105, 0.125)
ax2.set_xlabel("关闭该轨道后的指标变化量（Δ = 消融后 − 完整波弦）", fontsize=10)
ax2.set_title("图 B：Test 盲测集逐轨道消融实验归因分析", fontsize=12, fontweight="bold", pad=12)
ax2.grid(axis="x", linestyle="--", alpha=0.35)
ax2.set_axisbelow(True)
ax2.spines["top"].set_visible(False)
ax2.spines["right"].set_visible(False)
ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.13), ncol=1, frameon=False, fontsize=8.8)

fig.suptitle(
    "语义波弦精准检索引擎 Phase 1 评测结果（90 份真实法规 / 6,374 条文块 / 20 条盲测查询）",
    fontsize=13.5,
    fontweight="bold",
    y=0.98,
)
plt.tight_layout(rect=[0, 0.08, 1, 0.93])

out1 = os.path.join(BASE_DIR, "eval", "benchmark_comparison.png")
plt.savefig(out1, dpi=180, bbox_inches="tight")
print("Saved chart to:", out1)
if len(sys.argv) > 1:
    shutil.copyfile(out1, sys.argv[1])
    print("Copied chart to:", sys.argv[1])
