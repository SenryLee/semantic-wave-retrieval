"""语义波弦检索与规则执行。结构化核验无需加载向量模型。"""

from .config import WaveConfig

__all__ = ["WaveConfig", "WaveSearchEngine"]


def __getattr__(name: str):
    if name == "WaveSearchEngine":
        from .engine import WaveSearchEngine

        return WaveSearchEngine
    raise AttributeError(name)
