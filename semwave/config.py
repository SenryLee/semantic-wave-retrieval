"""配置与超参数定义（含消融开关与意图权重）。"""

from dataclasses import dataclass, field
from typing import Dict, Tuple


@dataclass
class WaveConfig:
    # 模型配置
    embed_model: str = "BAAI/bge-small-zh-v1.5"
    rerank_model: str = "BAAI/bge-reranker-base"
    query_instruction: str = "为这个句子生成表示以用于检索相关文章："

    # 切分参数
    max_chunk_chars: int = 600
    chunk_overlap_sents: int = 1

    # 轨道 1：DCT 频谱参数
    dct_resample_len: int = 16
    dct_low_order: int = 3       # k = 0, 1, 2
    dct_high_end: int = 9        # k = 3..8 (6阶)

    # 轨道 3：Box 峰谷包络参数
    box_quantile: float = 0.10
    box_margin_ratio: float = 0.05
    max_key_phrases: int = 8

    # L1 意图通道权重: (w_low, w_high, w_vec, w_bm25, w_anc)
    intent_weights: Dict[str, Tuple[float, float, float, float, float]] = field(
        default_factory=lambda: {
            "default": (0.28, 0.10, 0.27, 0.23, 0.12),
            "anchor": (0.15, 0.12, 0.18, 0.23, 0.32),
            "polarity": (0.26, 0.12, 0.27, 0.23, 0.12),
            "multi_req": (0.28, 0.10, 0.25, 0.22, 0.15),
            "role": (0.26, 0.10, 0.27, 0.23, 0.14),
        }
    )

    # L1 突触能量阈值与候选数
    energy_tau: float = 0.28
    bm25_exempt_top_m: int = 25
    l1_top_n: int = 80

    # L2 综合分权重: (alpha_E, alpha_Comp, alpha_Pur, alpha_ReqCov, alpha_Phase)
    # v1.1：降低 L2 相位硬压制，改用软融合，避免在进入 L3 前误杀复合句正解
    l2_alpha: Tuple[float, float, float, float, float] = (0.45, 0.19, 0.08, 0.20, 0.08)
    l2_phase_conflict_penalty: float = 0.02
    l2_role_conflict_penalty: float = 0.015
    req_hit_threshold: float = 0.52
    l2_top_n: int = 20

    # L3 融合权重（L3 验证器分数 vs L2 波弦分，v1.1 软加权 + 证据告警）
    l3_rerank_weight: float = 0.70
    l3_l2_weight: float = 0.30
    phase_conflict_penalty: float = 0.08
    role_conflict_penalty: float = 0.04
    exception_hit_bonus: float = 0.04
    phase_consistent_bonus: float = 0.02
    older_version_penalty: float = 0.015

    # 消融开关（默认全开）
    use_dct: bool = True
    use_phase: bool = True
    use_box: bool = True
    use_anchor: bool = True
    use_l3: bool = True
    use_bm25: bool = True
    use_energy_gate: bool = True
