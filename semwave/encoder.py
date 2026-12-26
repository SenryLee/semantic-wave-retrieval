"""轨道 1（句轴 DCT 谐波）与轨道 3（Box 峰谷包络）自动编码器。"""

from typing import List, Tuple
import numpy as np
from scipy.fft import dct
from sentence_transformers import SentenceTransformer

from .config import WaveConfig


def _l2_normalize(arr: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    norm = np.linalg.norm(arr, axis=-1, keepdims=True)
    return arr / np.maximum(norm, eps)


def resample_sequence(X: np.ndarray, target_len: int = 16) -> np.ndarray:
    """
    将块内句子向量序列 X (n, d) 重采样到固定长度 N=target_len:
    - n == 1: 常数复制
    - 1 < n < N: 线性插值
    - n == N: 直接返回
    - n > N: 按位置分桶平均池化
    """
    n, d = X.shape
    if n == 1:
        return np.repeat(X, target_len, axis=0)
    if n == target_len:
        return X.copy()
    if n < target_len:
        src_pos = np.linspace(0.0, 1.0, n)
        dst_pos = np.linspace(0.0, 1.0, target_len)
        out = np.empty((target_len, d), dtype=np.float32)
        for j in range(d):
            out[:, j] = np.interp(dst_pos, src_pos, X[:, j])
        return out
    # n > target_len: 按位置等分平均池化
    edges = np.linspace(0, n, target_len + 1)
    out = np.empty((target_len, d), dtype=np.float32)
    for t in range(target_len):
        s = int(np.floor(edges[t]))
        e = max(s + 1, int(np.ceil(edges[t + 1])))
        out[t] = X[s:e].mean(axis=0)
    return out


def compute_dct_harmonics(
    sent_vecs: np.ndarray,
    target_len: int = 16,
    low_order: int = 3,
    high_end: int = 9,
) -> Tuple[np.ndarray, np.ndarray, bool]:
    """
    对块内句子向量序列沿句轴做正交 Type-II DCT:
    返回 (c_low_norm, c_high_norm, has_high)
    """
    n, d = sent_vecs.shape
    resampled = resample_sequence(sent_vecs.astype(np.float32), target_len)
    coeffs = dct(resampled, type=2, norm="ortho", axis=0)  # (N, d)

    low_flat = coeffs[:low_order].reshape(-1).astype(np.float32)
    c_low = _l2_normalize(low_flat)

    high_dim = (high_end - low_order) * d
    if n <= 1:
        return c_low, np.zeros(high_dim, dtype=np.float32), False

    high_flat = coeffs[low_order:high_end].reshape(-1).astype(np.float32)
    norm_h = float(np.linalg.norm(high_flat))
    if norm_h < 1e-8:
        return c_low, np.zeros(high_dim, dtype=np.float32), False
    c_high = high_flat / norm_h
    return c_low, c_high, True


def compute_box_bounds(
    point_cloud: np.ndarray,
    quantile: float = 0.10,
    margin: np.ndarray | None = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    基于点云 (k, d) 构造高维轴对齐峰谷包络 [box_min, box_max]。
    点数 < 5 时取 min/max，否则取 q 与 1-q 分位数，外加平滑边距 margin。
    """
    k = point_cloud.shape[0]
    if k < 5:
        lo = point_cloud.min(axis=0).astype(np.float32)
        hi = point_cloud.max(axis=0).astype(np.float32)
    else:
        lo = np.quantile(point_cloud, quantile, axis=0).astype(np.float32)
        hi = np.quantile(point_cloud, 1.0 - quantile, axis=0).astype(np.float32)
    if margin is not None:
        lo = lo - margin
        hi = hi + margin
    return lo, hi


class WaveEncoder:
    """封装 bge-small-zh-v1.5 批量编码与波弦轨道计算。"""

    def __init__(self, config: WaveConfig):
        self.config = config
        self._model: SentenceTransformer | None = None

    @property
    def model(self) -> SentenceTransformer:
        if self._model is None:
            self._model = SentenceTransformer(self.config.embed_model, device="cpu")
        return self._model

    def encode_texts(self, texts: List[str], is_query: bool = False, batch_size: int = 128) -> np.ndarray:
        if not texts:
            return np.zeros((0, 512), dtype=np.float32)
        inp = [self.config.query_instruction + t for t in texts] if is_query else texts
        vecs = self.model.encode(
            inp,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return np.asarray(vecs, dtype=np.float32)
